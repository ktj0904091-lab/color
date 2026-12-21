create table if not exists results(
  id text primary key,
  created_at timestamptz not null default now(),
  age int not null, gender text not null,
  lab_raw jsonb not null, lab jsonb not null,
  season text not null, second text, confidence text not null,
  survey_answers jsonb, survey_season text, survey_match text,
  satisfaction int check (satisfaction between 1 and 5),
  ai_text text, ai_generated boolean not null default false,
  ai_clothes jsonb, ai_accessories jsonb
);
create index if not exists results_created_idx on results(created_at);
alter table results enable row level security; -- 백엔드는 service 연결(DATABASE_URL)로 접근

-- 기준 표본: 계절별 기준점 산출에 쓴 자료에서 뽑은 100건(식별 정보 없음). 7일 삭제 대상 아님.
create table if not exists reference_samples(
  id serial primary key, season text not null, l double precision not null, a double precision not null, b double precision not null);
alter table reference_samples enable row level security;
