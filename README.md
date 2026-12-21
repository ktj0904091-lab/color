# 퍼스널컬러 진단 사이트 test
1. Supabase SQL Editor: backend/schema.sql 실행 -> supabase/reference_samples_insert.sql 실행
2. Render(백엔드): Root=backend, Build `pip install -r requirements.txt`, Start `uvicorn main:app --host 0.0.0.0 --port $PORT`
   환경변수: DATABASE_URL, OPENAI_API_KEY, FRONT_ORIGINS(프론트 주소), 선택: AI_MODEL, DAILY_AI_LIMIT, AI_MAX_TOKENS
3. Vercel(프론트): Root=frontend (API 주소는 index.html, dashboard.html에 이미 설정됨)
