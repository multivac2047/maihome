-- MAIHome Data Collection Schema (PostgreSQL)
-- Run: docker exec -i maihome-postgres psql -U maihome -d maihome_data < schema.sql

-- Users: one row per telegram user
CREATE TABLE IF NOT EXISTS users (
  id BIGSERIAL PRIMARY KEY,
  telegram_id VARCHAR(64) NOT NULL UNIQUE,
  name VARCHAR(255),
  language VARCHAR(16),                          -- 'fa','en','nl'
  consent BOOLEAN NOT NULL DEFAULT FALSE,
  consent_date TIMESTAMPTZ,
  created_at TIMESTAMPTZ DEFAULT NOW(),
  updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Questions: 31 profile questions (fixed list)
CREATE TABLE IF NOT EXISTS questions (
  id SERIAL PRIMARY KEY,
  q_num SMALLINT NOT NULL UNIQUE CHECK (q_num BETWEEN 1 AND 31),
  text TEXT NOT NULL
);

-- Answers: user's response to each question
CREATE TABLE IF NOT EXISTS answers (
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  question_id INT NOT NULL REFERENCES questions(id) ON DELETE RESTRICT,
  answer TEXT,
  updated_at TIMESTAMPTZ DEFAULT NOW(),
  PRIMARY KEY (user_id, question_id)
);
CREATE INDEX IF NOT EXISTS idx_answers_user ON answers (user_id);
CREATE INDEX IF NOT EXISTS idx_answers_question ON answers (question_id);

-- Chat history: append-only message log
CREATE TABLE IF NOT EXISTS chat_history (
  id BIGSERIAL PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  direction VARCHAR(16) NOT NULL CHECK (direction IN ('user', 'assistant', 'system')),
  text TEXT,
  meta JSONB,
  created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_chat_history_user ON chat_history (user_id);
CREATE INDEX IF NOT EXISTS idx_chat_history_user_time ON chat_history (user_id, created_at);

-- Feedback: user rating 0-10
CREATE TABLE IF NOT EXISTS feedback (
  id BIGSERIAL PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  rating SMALLINT NOT NULL CHECK (rating BETWEEN 0 AND 10),
  comment TEXT,
  created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback (user_id);

-- Guardrail events: safety/policy logs
CREATE TABLE IF NOT EXISTS guardrail_events (
  id BIGSERIAL PRIMARY KEY,
  user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
  event_type VARCHAR(64) NOT NULL,
  severity VARCHAR(16) DEFAULT 'low' CHECK (severity IN ('low', 'medium', 'high')),
  details JSONB,
  created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_guardrail_user_time ON guardrail_events (user_id, created_at);

-- Placeholder questions (replace with actual 31 questions)
INSERT INTO questions (q_num, text) VALUES
(1, 'What is your full name?'),
(2, 'What is your date of birth?'),
(3, 'What is your current occupation?'),
(4, 'What is your highest education level?'),
(5, 'What is your primary language?'),
(6, 'What country do you live in?'),
(7, 'What city do you live in?'),
(8, 'What is your relationship status?'),
(9, 'Do you have children?'),
(10, 'What are your main hobbies?'),
(11, 'What is your work experience?'),
(12, 'What are your career goals?'),
(13, 'What skills do you want to develop?'),
(14, 'What is your monthly income range?'),
(15, 'What are your financial goals?'),
(16, 'What is your health status?'),
(17, 'Do you exercise regularly?'),
(18, 'What is your diet like?'),
(19, 'Do you have any allergies?'),
(20, 'What medications do you take?'),
(21, 'What is your living situation?'),
(22, 'Do you own or rent your home?'),
(23, 'What is your transportation method?'),
(24, 'What are your short-term goals?'),
(25, 'What are your long-term goals?'),
(26, 'What challenges do you face?'),
(27, 'What motivates you?'),
(28, 'What are your values?'),
(29, 'Who are your emergency contacts?'),
(30, 'What support do you need?'),
(31, 'Any additional information?')
ON CONFLICT (q_num) DO NOTHING;
