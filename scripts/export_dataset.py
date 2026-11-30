#!/usr/bin/env python3
"""
MAI-Home dataset export.

Produces a timestamped folder under data/exports/ containing:

  raw/
    users.json             Pseudonymised participant rows (no telegram_id, no username).
    questions.json         Reference data: 17 questions, EN + NL text, options.
    answers.json           Every answer joined with question metadata; multi_select
                           answers parsed back into JSON arrays.
    chat_history.json      Verbatim chat messages, pseudonymised participant_id.
    consent_status.json    Consent lifecycle (accepted / declined / withdrawn).
    guardrail_events.json  Moderation-flagged events (pseudonymised).

  aggregated/
    by_pc4.json            Per-PC4 rollup ready for a map app.
    by_question.json       Answer distribution per question.

  summary.json             Top-line counts + GDPR handling note.
  participant_map.private.json
                           internal user_id -> participant_id mapping.
                           NEVER share with downstream apps. .gitignored.

Usage:
  python3 scripts/export_dataset.py [--output-dir <path>] [--k-anonymity <int>]

Re-runs are idempotent in structure but produce a fresh timestamped folder each
time. Pseudonyms are assigned by ascending internal user_id so they're stable
within a single export but may shift between exports if new users register.
"""
import argparse, datetime, json, pathlib, subprocess, sys

ROOT = pathlib.Path('/data/maihomestorage/maihome')
DEFAULT_OUT = ROOT / 'data' / 'exports'


def psql(query: str):
    """Run a psql query that returns a single JSON value. Returns parsed JSON or None."""
    cmd = ['docker','exec','maihome-postgres','psql',
           '-U','maihome','-d','maihome_data','-tAX','-c', query]
    r = subprocess.run(cmd, capture_output=True, text=True, check=True)
    out = r.stdout.strip()
    return json.loads(out) if out and out != '' else None


def parse_answer(raw, qtype):
    """Multi-select answers are stored as a JSON-stringified array. Parse them back."""
    if qtype == 'multi_select' and isinstance(raw, str) and raw.startswith('['):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return raw


def build_pseudonyms(users):
    """Stable participant_id assignment ordered by ascending internal user_id."""
    return {u['id']: f"P{i:04d}" for i, u in enumerate(users, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--output-dir', default=str(DEFAULT_OUT))
    ap.add_argument('--k-anonymity', type=int, default=1,
                    help='Suppress PC4 cells with n_participants < k in aggregated views. '
                         'Use 5 for production sharing; 1 (default) for internal dev.')
    args = ap.parse_args()

    ts = datetime.datetime.utcnow().strftime('%Y-%m-%dT%H-%M-%SZ')
    out_dir = pathlib.Path(args.output_dir) / f'maihome_dataset_{ts}'
    raw_dir, agg_dir = out_dir / 'raw', out_dir / 'aggregated'
    raw_dir.mkdir(parents=True, exist_ok=True)
    agg_dir.mkdir(parents=True, exist_ok=True)

    print(f'Exporting to: {out_dir}')

    # -- users + pseudonym map -----------------------------------------------
    users_raw = psql("""
      SELECT COALESCE(json_agg(json_build_object(
          'id', id, 'language', language, 'consent', consent,
          'consent_date', consent_date, 'created_at', created_at
        ) ORDER BY id), '[]'::json)
      FROM users
    """) or []
    pseud = build_pseudonyms(users_raw)

    json.dump(
        [{'participant_id': pseud[u['id']],
          'language': u['language'], 'consent': u['consent'],
          'consent_date': u['consent_date'], 'created_at': u['created_at']}
         for u in users_raw],
        open(raw_dir / 'users.json','w'), indent=2, default=str
    )

    # private mapping (kept out of git via .gitignore)
    json.dump(
        {str(u['id']): pseud[u['id']] for u in users_raw},
        open(out_dir / 'participant_map.private.json','w'), indent=2
    )

    # -- questions -----------------------------------------------------------
    questions = psql("""
      SELECT COALESCE(json_agg(json_build_object(
          'q_num', q_num, 'question_key', question_key,
          'text_en', text, 'text_nl', text_nl,
          'type', question_type, 'options_en', options, 'options_nl', options_nl
        ) ORDER BY q_num), '[]'::json)
      FROM questions
    """) or []
    json.dump(questions, open(raw_dir / 'questions.json','w'), indent=2, default=str)

    # -- answers (with parsed multi_select) ---------------------------------
    answers_raw = psql("""
      SELECT COALESCE(json_agg(json_build_object(
          'user_id', a.user_id, 'q_num', q.q_num,
          'question_text_en', q.text, 'question_type', q.question_type,
          'answer_raw', a.answer, 'updated_at', a.updated_at
        ) ORDER BY a.user_id, q.q_num), '[]'::json)
      FROM answers a JOIN questions q ON a.question_id = q.id
    """) or []
    answers_out = [
        {'participant_id': pseud.get(a['user_id'], f"unknown_{a['user_id']}"),
         'q_num': a['q_num'],
         'question_text_en': a['question_text_en'],
         'question_type': a['question_type'],
         'answer': parse_answer(a['answer_raw'], a['question_type']),
         'updated_at': a['updated_at']}
        for a in answers_raw
    ]
    json.dump(answers_out, open(raw_dir / 'answers.json','w'), indent=2, default=str)

    # -- chat history (for topic modelling) ---------------------------------
    chat_raw = psql("""
      SELECT COALESCE(json_agg(json_build_object(
          'user_id', user_id, 'direction', direction,
          'text', text, 'created_at', created_at
        ) ORDER BY created_at), '[]'::json)
      FROM chat_history
    """) or []
    chat_out = [
        {'participant_id': pseud.get(c['user_id'], f"unknown_{c['user_id']}"),
         'direction': c['direction'], 'text': c['text'],
         'created_at': c['created_at']}
        for c in chat_raw
    ]
    json.dump(chat_out, open(raw_dir / 'chat_history.json','w'), indent=2, default=str)

    # -- consent status -----------------------------------------------------
    consent_raw = psql("""
      SELECT COALESCE(json_agg(json_build_object(
          'user_id', user_id, 'status', status, 'changed_at', changed_at
        ) ORDER BY changed_at), '[]'::json)
      FROM consent_status
    """) or []
    consent_out = [
        {'participant_id': pseud.get(c['user_id'], f"unknown_{c['user_id']}"),
         'status': c['status'], 'changed_at': c['changed_at']}
        for c in consent_raw
    ]
    json.dump(consent_out, open(raw_dir / 'consent_status.json','w'), indent=2, default=str)

    # -- guardrail events ---------------------------------------------------
    gr_raw = psql("""
      SELECT COALESCE(json_agg(json_build_object(
          'user_id', user_id, 'event_type', event_type,
          'severity', severity, 'created_at', created_at,
          'path', details->>'path',
          'categories_flagged', (
            SELECT json_object_agg(k, v) FROM jsonb_each(details->'moderation_result'->'categories') AS t(k,v)
            WHERE v::text = 'true'
          )
        ) ORDER BY created_at), '[]'::json)
      FROM guardrail_events
    """) or []
    gr_out = [
        {'participant_id': pseud.get(g['user_id'], f"unknown_{g['user_id']}") if g['user_id'] else None,
         'event_type': g['event_type'], 'severity': g['severity'],
         'created_at': g['created_at'], 'path': g['path'],
         'categories_flagged': g['categories_flagged']}
        for g in gr_raw
    ]
    json.dump(gr_out, open(raw_dir / 'guardrail_events.json','w'), indent=2, default=str)

    # -- aggregated: by_pc4 -------------------------------------------------
    # Build in Python so we can apply k-anonymity cleanly.
    pc4_answers = {}    # pc4 -> set of user_ids
    user_pc4 = {}       # user_id -> pc4
    for a in answers_raw:
        if a['q_num'] == 1 and a['answer_raw']:
            pc4 = str(a['answer_raw']).strip()
            user_pc4[a['user_id']] = pc4
            pc4_answers.setdefault(pc4, set()).add(a['user_id'])

    # group all answers by pc4
    by_pc4 = []
    for pc4, uids in sorted(pc4_answers.items()):
        if len(uids) < args.k_anonymity:
            continue
        rows = {'pc4': pc4, 'n_participants': len(uids), 'questions': {}}
        # language split for this PC4
        lang = {}
        for u in users_raw:
            if u['id'] in uids:
                lang[u['language'] or 'unknown'] = lang.get(u['language'] or 'unknown', 0) + 1
        rows['language_split'] = lang
        # answer distributions per q_num (excluding postcode itself)
        for a in answers_raw:
            if a['user_id'] in uids and a['q_num'] != 1:
                parsed = parse_answer(a['answer_raw'], a['question_type'])
                qkey = f"q{a['q_num']:02d}"
                rows['questions'].setdefault(qkey, {
                    'q_num': a['q_num'],
                    'question_text_en': a['question_text_en'],
                    'type': a['question_type'],
                    'responses': []
                })
                rows['questions'][qkey]['responses'].append(parsed)
        by_pc4.append(rows)
    json.dump(by_pc4, open(agg_dir / 'by_pc4.json','w'), indent=2, default=str)

    # -- aggregated: by_question --------------------------------------------
    by_q = []
    for q in questions:
        responses = []
        for a in answers_raw:
            if a['q_num'] == q['q_num']:
                responses.append(parse_answer(a['answer_raw'], q['type']))
        # For choice / multi_select compute counts. For free text just list.
        if q['type'] == 'choice':
            counts = {}
            for r in responses:
                counts[str(r)] = counts.get(str(r), 0) + 1
            distribution = counts
        elif q['type'] == 'multi_select':
            counts = {}
            for r in responses:
                if isinstance(r, list):
                    for item in r:
                        counts[str(item)] = counts.get(str(item), 0) + 1
                else:
                    counts[str(r)] = counts.get(str(r), 0) + 1
            distribution = counts
        else:
            distribution = {'raw_values': responses}
        by_q.append({
            'q_num': q['q_num'],
            'question_text_en': q['text_en'],
            'question_text_nl': q['text_nl'],
            'type': q['type'],
            'n_responses': len(responses),
            'distribution': distribution
        })
    json.dump(by_q, open(agg_dir / 'by_question.json','w'), indent=2, default=str)

    # -- summary ------------------------------------------------------------
    summary = {
        'export_timestamp_utc': ts,
        'export_dir': str(out_dir),
        'k_anonymity_threshold': args.k_anonymity,
        'total_participants': len(users_raw),
        'total_consented': sum(1 for u in users_raw if u['consent']),
        'total_answers': len(answers_raw),
        'total_chat_messages': len(chat_raw),
        'total_consent_events': len(consent_raw),
        'total_guardrail_events': len(gr_raw),
        'distinct_pc4': len(pc4_answers),
        'pc4_after_k_anonymity': len(by_pc4),
        'language_split': {l: sum(1 for u in users_raw if (u['language'] or '') == l)
                           for l in {(u['language'] or '') for u in users_raw}},
        'gdpr_handling': (
            'Telegram identifiers (telegram_id, username, chat_id) are NOT included. '
            'Internal user_ids are replaced with stable participant_id pseudonyms. '
            'The private mapping file participant_map.private.json is kept out of git. '
            'Chat content is preserved verbatim for topic modelling — treat as personal '
            'data per the project Privacy Notice; do not share raw chat with third parties.'
        )
    }
    json.dump(summary, open(out_dir / 'summary.json','w'), indent=2, default=str)

    # Print headline
    print('\n✓ Export complete.')
    for k, v in summary.items():
        if k == 'gdpr_handling':
            continue
        print(f'  {k:30s} {v}')
    print(f'\n  k-anonymity threshold:        {args.k_anonymity}')
    print(f'  Private map (do NOT share):   {out_dir / "participant_map.private.json"}')


if __name__ == '__main__':
    main()
