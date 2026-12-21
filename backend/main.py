import os, json, secrets, asyncio, html as _h
from urllib.parse import quote
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
import psycopg2, psycopg2.extras

DATABASE_URL = os.environ["DATABASE_URL"]            # Supabase PostgreSQL
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
AI_MODEL = os.getenv("AI_MODEL", "gpt-6-luna")        # PRD 모델명. 실제 사용 가능 여부는 계정에서 확인
DAILY_AI_LIMIT = int(os.getenv("DAILY_AI_LIMIT", "300"))
FRONT_ORIGINS = os.getenv("FRONT_ORIGINS", "*").split(",")
RETENTION_DAYS = 7
AI_MAX_TOKENS = int(os.getenv("AI_MAX_TOKENS", "500"))
MIN_POSITION_N = int(os.getenv("MIN_POSITION_N", "5"))

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=FRONT_ORIGINS, allow_methods=["*"], allow_headers=["*"])

FALLBACK = {
 "봄": "밝고 따뜻한 톤으로 측정되었습니다. 맑고 화사한 웜 계열 색이 잘 어울릴 가능성이 높습니다.",
 "여름": "밝고 차분한 쿨 톤으로 측정되었습니다. 부드럽고 연한 쿨 계열 색이 잘 어울릴 가능성이 높습니다.",
 "가을": "깊고 따뜻한 톤으로 측정되었습니다. 차분하고 짙은 웜 계열 색이 잘 어울릴 가능성이 높습니다.",
 "겨울": "깊고 선명한 쿨 톤으로 측정되었습니다. 대비가 분명한 쿨 계열 색이 잘 어울릴 가능성이 높습니다."}
REC = {
 "봄": {"clothes": ["코랄·살구색 니트나 셔츠", "아이보리·크림색 가디건", "연한 베이지 팬츠나 데님"],
        "accessories": ["골드 톤 귀걸이·목걸이", "밝은 갈색 가죽 시계", "연한 카멜색 가방"]},
 "여름": {"clothes": ["라벤더·스카이블루 셔츠", "소프트 그레이 니트", "연한 핑크 블라우스"],
        "accessories": ["실버 톤 귀걸이", "파스텔 컬러 스카프", "로즈 톤 안경테"]},
 "가을": {"clothes": ["카키·올리브 셔츠", "브라운·테라코타 니트", "머스터드 계열 상의"],
        "accessories": ["골드·브론즈 톤 액세서리", "카멜·브라운 가죽 벨트", "호박색 뿔테 안경"]},
 "겨울": {"clothes": ["네이비·블랙 재킷", "순백색 셔츠", "버건디·로열블루 포인트 상의"],
        "accessories": ["실버 체인 목걸이", "블랙 메탈 시계", "선명한 대비색 스카프"]}}
PALETTE = {"봄":["#FF9E80","#FFD54F","#AED581","#FFB74D","#F48FB1","#FFE0B2"],
 "여름":["#B39DDB","#90CAF9","#F8BBD0","#B0BEC5","#CE93D8","#E1BEE7"],
 "가을":["#8D6E63","#A1887F","#C0792B","#6B8E23","#BF5B3E","#D4A24C"],
 "겨울":["#0D1B5E","#B71C1C","#FFFFFF","#212121","#6A1B9A","#00695C"]}

@contextmanager
def db():
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        yield conn.cursor(); conn.commit()
    finally:
        conn.close()

def cleanup():
    with db() as cur:
        cur.execute("delete from results where created_at < now() - %s::interval", (f"{RETENTION_DAYS} days",))

async def cleanup_loop():
    while True:
        try: cleanup()
        except Exception as e: print("cleanup error", e)
        await asyncio.sleep(3600)

@app.on_event("startup")
async def _startup():
    asyncio.create_task(cleanup_loop())

class ResultIn(BaseModel):
    age: int = Field(ge=10, le=99)
    gender: str
    lab_raw: list[float]
    lab: list[float]
    season: str
    second: str | None = None
    confidence: str
    survey_answers: list[int]
    survey_season: str | None = None
    survey_match: str | None = None

class SatIn(BaseModel):
    satisfaction: int = Field(ge=1, le=5)

def make_explanation(r: ResultIn):
    """설명·의상·악세서리를 한 번의 호출로 생성. 반환: (설명, 의상 3개, 악세서리 3개, AI생성여부)"""
    fb = (FALLBACK[r.season], REC[r.season]["clothes"], REC[r.season]["accessories"], False)
    if not OPENAI_API_KEY:
        return fb
    with db() as cur:
        cur.execute("select count(*) c from results where ai_generated and created_at::date = now()::date")
        if cur.fetchone()["c"] >= DAILY_AI_LIMIT:
            return fb
    try:
        from openai import OpenAI
        client = OpenAI(api_key=OPENAI_API_KEY, timeout=20)
        prompt = (f"진단 계절: {r.season}\nLab: L {r.lab[0]:.1f}, a {r.lab[1]:.1f}, b {r.lab[2]:.1f}\n"
                  f"신뢰도: {r.confidence}\n설문 판정: {r.survey_season or '보류'} (카메라와 {r.survey_match or '비교 불가'})")
        sys = ('너는 퍼스널컬러 결과를 친근한 한국어로 알려 주는 도우미다. 반드시 JSON 객체 하나만 출력한다. '
               '형식: {"explanation": 3~4문장 설명, "clothes": 어울리는 의상 정확히 3개, "accessories": 어울리는 악세서리 정확히 3개}. '
               'clothes와 accessories 항목은 색과 아이템(또는 금속 톤·소재)을 함께 적고 각각 25자 이내로 쓴다. '
               '성별을 알 수 없으므로 성별 중립으로 쓴다. 피부 질환이나 건강은 언급하지 않는다. 외모를 평가하지 않는다. '
               '신뢰도가 낮으면 explanation에 그 사실과 재촬영 권장을 포함한다.')
        out = client.chat.completions.create(model=AI_MODEL, max_completion_tokens=AI_MAX_TOKENS,
              response_format={"type": "json_object"},
              messages=[{"role": "system", "content": sys}, {"role": "user", "content": prompt}])
        data = json.loads(out.choices[0].message.content or "{}")
        exp = str(data.get("explanation", "")).strip()
        cl = [str(x).strip() for x in data.get("clothes", []) if str(x).strip()][:3]
        ac = [str(x).strip() for x in data.get("accessories", []) if str(x).strip()][:3]
        if not exp:
            return fb
        return exp, (cl if len(cl) == 3 else fb[1]), (ac if len(ac) == 3 else fb[2]), True
    except Exception as e:
        print("openai error", e)
        return fb

@app.post("/api/results")
def create_result(r: ResultIn):
    if r.season not in FALLBACK or r.gender not in ("남", "여") or len(r.lab) != 3:
        raise HTTPException(400, "invalid")
    rid = secrets.token_urlsafe(16)
    text, clothes, acc, gen = make_explanation(r)
    with db() as cur:
        cur.execute("""insert into results(id,age,gender,lab_raw,lab,season,second,confidence,survey_answers,
            survey_season,survey_match,ai_text,ai_generated,ai_clothes,ai_accessories) values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (rid, r.age, r.gender, json.dumps(r.lab_raw), json.dumps(r.lab), r.season, r.second, r.confidence,
             json.dumps(r.survey_answers), r.survey_season, r.survey_match, text, gen,
             json.dumps(clothes, ensure_ascii=False), json.dumps(acc, ensure_ascii=False)))
    return {"id": rid, "explanation": text, "clothes": clothes, "accessories": acc}

@app.post("/api/results/{rid}/satisfaction")
def set_sat(rid: str, s: SatIn):
    with db() as cur:
        cur.execute("update results set satisfaction=%s where id=%s", (s.satisfaction, rid))
        if cur.rowcount == 0: raise HTTPException(404)
    return {"ok": True}

@app.get("/api/results/{rid}")
def get_result(rid: str):
    with db() as cur:
        cur.execute("select id,season,second,confidence,lab,ai_text,ai_clothes,ai_accessories,created_at from results where id=%s", (rid,))
        row = cur.fetchone()
    if not row: raise HTTPException(404, "만료되었거나 없는 결과입니다.")
    row["created_at"] = row["created_at"].isoformat()
    return row

@app.get("/api/results/{rid}/position")
def position(rid: str):
    """기준 표본(reference_samples) + 실제 사용자(results)를 합친 분포에서 내 위치를 계산."""
    with db() as cur:
        cur.execute("select season, lab from results where id=%s", (rid,))
        me = cur.fetchone()
        if not me: raise HTTPException(404)
        L, A, B = [float(x) for x in me["lab"]]
        cur.execute("""with pool as (
              select season, (lab->>0)::float l, (lab->>1)::float a, (lab->>2)::float b, 'user' src from results
              union all
              select season, l, a, b, 'ref' src from reference_samples)
            select count(*) n, count(*) filter (where src='ref') n_ref,
              count(*) filter (where l < %s) l_lt, count(*) filter (where l = %s) l_eq,
              count(*) filter (where a < %s) a_lt, count(*) filter (where a = %s) a_eq,
              count(*) filter (where b < %s) b_lt, count(*) filter (where b = %s) b_eq,
              count(*) filter (where season = %s) same
            from pool""", (L, L, A, A, B, B, me["season"]))
        row = cur.fetchone()
        cur.execute("select season, a, b, 'ref' src from reference_samples")
        pts = cur.fetchall()
        cur.execute("""select season, (lab->>1)::float a, (lab->>2)::float b, 'user' src from results
            where id <> %s order by random() limit 200""", (rid,))
        pts += cur.fetchall()
    n = row["n"]
    pct = lambda lt, eq: round((lt + 0.5 * eq) / n * 100, 1) if n else None
    return {"n": n, "n_ref": row["n_ref"], "n_user": n - row["n_ref"], "ready": n >= MIN_POSITION_N, "min_n": MIN_POSITION_N,
            "L_pct": pct(row["l_lt"], row["l_eq"]), "a_pct": pct(row["a_lt"], row["a_eq"]), "b_pct": pct(row["b_lt"], row["b_eq"]),
            "same_season": row["same"], "me": {"L": L, "a": A, "b": B, "season": me["season"]}, "points": pts}

@app.get("/r/{rid}", response_class=HTMLResponse)
def result_page(rid: str):
    try: r = get_result(rid)
    except HTTPException:
        return HTMLResponse("<meta name=viewport content='width=device-width'><body style='font-family:sans-serif;padding:24px'>만료되었거나 없는 결과입니다. (결과는 7일 후 삭제됩니다)", 404)
    s = r["season"]; lab = r["lab"]; e = _h.escape
    sw = "".join(f"<span style='display:inline-block;width:44px;height:44px;border-radius:10px;margin:3px;background:{c}'></span>" for c in PALETTE[s])
    cl = r.get("ai_clothes") or REC[s]["clothes"]; ac = r.get("ai_accessories") or REC[s]["accessories"]
    li = lambda xs: "".join(f"<li><a style='color:#fff' target='_blank' rel='noopener noreferrer' href='https://search.shopping.naver.com/search/all?query={quote(str(x))}'>{e(str(x))} 🛒</a></li>" for x in xs)
    sec = lambda t, body: f"<div style='margin-top:14px'><b>{t}</b>{body}</div>"
    return f"""<!DOCTYPE html><html lang=ko><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>결과</title></head>
<body style="margin:0;font-family:system-ui;color:#fff;background:linear-gradient(135deg,#1f2a44,#5b3f6e,#b9786b);min-height:100vh;padding:16px">
<div style="background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.35);border-radius:20px;padding:20px;backdrop-filter:blur(18px)">
<div style="font-size:32px;font-weight:800">{s}</div><p>신뢰도 {r['confidence']}{' · 2순위 '+r['second'] if r['confidence']!='높음' and r['second'] else ''}</p>
<p>Lab L {lab[0]:.1f} / a {lab[1]:.1f} / b {lab[2]:.1f}</p><div>{sw}</div><p style="line-height:1.6">{e(r['ai_text'] or '')}</p>
{sec('추천 의상', '<ul style="line-height:1.7">'+li(cl)+'</ul>')}{sec('추천 악세서리', '<ul style="line-height:1.7">'+li(ac)+'</ul>')}
<small>이 페이지는 생성 7일 후 삭제됩니다.</small></div></body></html>"""

@app.get("/api/stats")
def stats():
    with db() as cur:
        out = {}
        def q(sql): cur.execute(sql); return cur.fetchall()
        out["season"] = q("select season k,count(*) n from results group by 1")
        out["age"] = q("select (age/5*5)::text k,count(*) n from results group by 1 order by 1")
        out["gender"] = q("select gender k,count(*) n from results group by 1")
        out["survey_match"] = q("select coalesce(survey_match,'보류') k,count(*) n from results group by 1")
        out["satisfaction_avg"] = q("select round(avg(satisfaction),2)::float v from results")[0]["v"]
        out["by_confidence"] = q("""select confidence k,count(*) n,round(avg(satisfaction),2)::float sat,
            round(100.0*avg((survey_match in ('완전 일치','웜·쿨만 일치','밝기만 일치'))::int) filter (where survey_match is not null),1)::float partial_match,
            round(100.0*avg((survey_match='완전 일치')::int) filter (where survey_match is not null),1)::float full_match
            from results group by 1""")
    return out

@app.get("/health")
def health(): return {"ok": True}
