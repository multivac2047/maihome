# SQL reference — workflow queries annotated

The workflow runs many Postgres queries from n8n nodes. This file documents the purpose and shape of each. Node names match the live workflow.

## User management

### `Get User from API` — UPSERT + SELECT user state

```sql
WITH upserted AS (
  INSERT INTO users (telegram_id, chat_id, name, username)
  VALUES (…from Telegram Trigger…)
  ON CONFLICT (telegram_id) DO UPDATE
    SET chat_id = EXCLUDED.chat_id,
        name    = EXCLUDED.name,
        updated_at = now()
  RETURNING id, telegram_id, chat_id, name, language, consent
)
SELECT u.*, COALESCE(w.current_stage,'start'),
       COALESCE(w.current_question,1), COALESCE(w.current_language,'en')
FROM upserted u
LEFT JOIN user_workflow_state w ON w.user_id = u.id;
```

Creates the user if missing, preserves language/consent on update, always returns exactly 1 row with the full state. Downstream IFs (Language Selected?, Consent Given?, Is Completed?) consume this.

### `Upsert User`, `Upsert User Voice`, `Upsert User Image`

Same INSERT-ON-CONFLICT pattern as above but without the trailing SELECT. Used on paths where `Get User from API` is the primary lookup and these are just insurance.

### `Fetch User Data`, `Get User Data for Chat`, `Image State`, `Refresh User Data After Language/Consent`

Plain SELECT joining `users` + `user_workflow_state`. Used after an UPDATE that might have changed state, to refresh what downstream nodes see.

---

## Answer storage

### `Save Answer` (text path, free-form answers)

```sql
WITH save_answer AS (
  INSERT INTO answers (user_id, question_id, question_key, answer)
  SELECT …, '<user text, apostrophe-escaped>'
  FROM questions q
  WHERE q.q_num = <current_question> AND 0 < current_question <= 16
  ON CONFLICT (user_id, question_id)
  DO UPDATE SET answer = EXCLUDED.answer, updated_at = now()
),
update_state AS (
  INSERT INTO user_workflow_state (user_id, current_question, current_stage)
  VALUES (…, next_q, CASE WHEN current_question >= 16 THEN 'completed' ELSE 'questionnaire' END)
  ON CONFLICT (user_id) DO UPDATE …
  RETURNING user_id, current_question, current_stage
)
SELECT * FROM update_state;
```

Escapes apostrophes via `.replace(/'/g, "''")` to prevent SQL syntax failure on participant text containing `'`.

### `Save Answer Callback` (button taps — single choice)

```sql
INSERT INTO answers (user_id, question_id, question_key, answer)
SELECT <id>, <qid>, question_key, options->>option_index
FROM questions WHERE id = <qid>
ON CONFLICT (user_id, question_id) DO UPDATE SET answer = EXCLUDED.answer
RETURNING user_id AS id, question_id;
```

Reads the option text from `questions.options[option_index]`.

### `Append MS Selection` (multi-select toggle)

```sql
WITH parsed AS (…parse msopt_<qid>_<idx>…),
     current_ans AS (SELECT COALESCE(answer::jsonb, '[]'::jsonb) AS arr FROM answers …),
     new_ans AS (SELECT CASE
       WHEN arr @> to_jsonb(val) THEN arr - val
       ELSE arr || jsonb_build_array(val)
     END AS new_arr …)
INSERT INTO answers (…) SELECT … (SELECT new_arr::text FROM new_ans)
ON CONFLICT (user_id, question_id) DO UPDATE SET answer = EXCLUDED.answer
RETURNING …;
```

Toggle semantics: if option already in answer array → remove; else → append. `jsonb @>` contains check, `jsonb -` removes.

### `Advance Question State` — next question + preserve completed

```sql
INSERT INTO user_workflow_state (user_id, current_question, current_stage)
VALUES (<id>, q_num+1, CASE WHEN q_num>=16 THEN 'completed' ELSE 'questionnaire' END)
ON CONFLICT (user_id) DO UPDATE
  SET current_question = CASE
    WHEN user_workflow_state.current_stage = 'completed' THEN user_workflow_state.current_question
    ELSE EXCLUDED.current_question
  END,
  current_stage = CASE
    WHEN user_workflow_state.current_stage = 'completed' THEN 'completed'
    ELSE EXCLUDED.current_stage
  END,
  last_updated = now()
RETURNING …;
```

The outer CASE preserves `completed` state so re-tapping an old button doesn't rewind the user.

---

## Language + consent

### `Update Language`

```sql
UPDATE users SET language = '<en|nl>', updated_at = now()
WHERE telegram_id = '<from callback>';
```

### `Update Consent` (agree path)

```sql
WITH consent_insert AS (
  INSERT INTO consent_status (user_id, status) VALUES (<id>, 'accepted') RETURNING user_id
)
UPDATE users SET consent = true, consent_date = now(), updated_at = now()
WHERE telegram_id = '<from callback>';
```

### `Save Decline Consent` (decline path)

```sql
INSERT INTO consent_status (user_id, status) VALUES (<id>, 'declined');
UPDATE users SET consent = false, consent_date = now() WHERE telegram_id = '<from callback>';
```

### `Withdraw Consent` (/withdraw slash command)

```sql
WITH ins AS (
  INSERT INTO consent_status (user_id, status, raw_payload)
  VALUES (<id>, 'withdrawn', jsonb_build_object('source','slash_command', 'execution_id', '…'))
)
UPDATE users SET consent = false, consent_date = now() WHERE id = <id>;
```

---

## Chat + guardrail logging

### `Save User Message (Text|Callback|Voice|Image)`

```sql
WITH ch AS (
  INSERT INTO chat_history (user_id, chat_id, direction, text, telegram_message_id, meta)
  VALUES (<id>, <chat_id>, 'user', '<path-specific text>', <msg_id>,
          jsonb_build_object('execution_id','…','path','text|callback|voice|image'))
  RETURNING user_id
)
SELECT u.*, COALESCE(w.…) FROM users u LEFT JOIN user_workflow_state w …
WHERE u.id = (SELECT user_id FROM ch);
```

INSERT + SELECT in CTE so output always has full user state. Text source varies per path:
- Text: raw `message.text` (apostrophe-escaped).
- Callback: `'[button] ' + callback_query.data`.
- Voice: Whisper transcript (escaped).
- Image: (node removed; images are not logged).

### `Save Chat Message` — assistant replies

```sql
INSERT INTO chat_history (user_id, chat_id, direction, text, telegram_message_id)
VALUES (…, 'assistant', <AI output, apostrophe-escaped>, <message_id>);
```

### `Rate Limit Check` / `Rate Limit Check (Voice)`

```sql
SELECT (SELECT count(*) FROM chat_history
        WHERE user_id = u.id AND direction='user'
        AND created_at > now() - interval '60 seconds') AS msg_count_60s,
       u.*, COALESCE(w.…)
FROM users u LEFT JOIN user_workflow_state w ON w.user_id = u.id
WHERE u.telegram_id = '<trigger>';
```

Single row with rate-limit count + full user state. Threshold > 20 msgs / 60 s.

### `Log Rate Limit (Voice|Text)` / `Log Content Violation (Voice|Text)`

```sql
INSERT INTO guardrail_events (user_id, event_type, severity, details)
VALUES (<id>, 'rate_limit_exceeded'|'content_flagged',
        'medium'|'high', jsonb_build_object(…))
RETURNING user_id, (SELECT language FROM users WHERE id = user_id) AS language;
```

---

## Question retrieval

### `Get Questions` — NL-aware

```sql
SELECT id, q_num, question_key, question_type, language,
       CASE WHEN '<user_lang>' = 'nl' AND text_nl    IS NOT NULL THEN text_nl    ELSE text    END AS text,
       CASE WHEN '<user_lang>' = 'nl' AND options_nl IS NOT NULL THEN options_nl ELSE options END AS options
FROM questions WHERE q_num = <current_question> LIMIT 1;
```

Returns the question in the user's language, falling back to English.

### `Get User Answers` — profile aggregation (Flow B)

```sql
SELECT u.*,
       (SELECT string_agg('Q' || q.q_num || ' — ' || q.text || E'\nAnswer: ' || a.answer,
                          E'\n\n' ORDER BY q.q_num)
        FROM answers a JOIN questions q ON q.id = a.question_id
        WHERE a.user_id = u.id) AS user_profile
FROM users u LEFT JOIN user_workflow_state w ON w.user_id = u.id
WHERE u.telegram_id = '<trigger>';
```

The entire profile as one human-readable block of text. Injected into the AI Agent prompt.

---

## Slash commands

### `Reset User Data`

```sql
WITH
  del_ans AS (DELETE FROM answers            WHERE user_id = <id>),
  del_ws  AS (DELETE FROM user_workflow_state WHERE user_id = <id>),
  del_cs  AS (DELETE FROM consent_status     WHERE user_id = <id>),
  upd_u   AS (UPDATE users SET language=NULL, consent=false, consent_date=NULL WHERE id = <id>)
SELECT <id> AS user_id, (SELECT language FROM users WHERE id = <id>) AS language;
```

Cascade delete via four CTEs + reset of `users` row. Cheaper than `DELETE FROM users … CASCADE` because the user row itself is kept (so `telegram_id` uniqueness stays).

### `Clear Language`

```sql
UPDATE users SET language = NULL WHERE id = <id> RETURNING id, language;
```

---

## AI Agent tool

### `Search Energy Advice` (via `postgresTool`)

```sql
SELECT situation_or_location_or_device AS situation, scenario, sub_scenario,
       suggestion, feasibility, usefulness
FROM synthetic_advice
WHERE situation_or_location_or_device ILIKE '%' || $1 || '%'
   OR scenario                        ILIKE '%' || $1 || '%'
   OR suggestion                      ILIKE '%' || $1 || '%'
ORDER BY usefulness DESC, feasibility DESC LIMIT 10;
```

`$1` is supplied at tool-call time by the AI Agent via `$fromAI('searchKeyword')`. Returns top-10 matches from the 5,770-row knowledge base.
