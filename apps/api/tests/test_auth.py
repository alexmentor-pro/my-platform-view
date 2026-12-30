from tests.conftest import PASSWORD


async def test_health(anon):
    r = await anon.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_me_requires_login(anon):
    assert (await anon.get("/api/auth/me")).status_code == 401


async def test_wrong_password(anon):
    r = await anon.post("/api/auth/login", json={"email": "master@example.com", "password": "nope-nope-nope"})
    assert r.status_code == 401


async def test_login_is_case_insensitive_and_sets_httponly_cookie(anon):
    r = await anon.post("/api/auth/login", json={"email": "Master@Example.Com", "password": PASSWORD})
    assert r.status_code == 200
    assert r.json()["role"] == "master"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


async def test_me_and_logout(teacher_a):
    me = await teacher_a.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["role"] == "teacher"
    assert (await teacher_a.post("/api/auth/logout")).status_code == 204
    assert (await teacher_a.get("/api/auth/me")).status_code == 401


async def test_stolen_cookie_is_dead_after_logout(anon):
    r = await anon.post("/api/auth/login", json={"email": "teacher.b@example.com", "password": PASSWORD})
    sid = r.cookies["sid"]
    await anon.post("/api/auth/logout")
    anon.cookies.set("sid", sid)
    assert (await anon.get("/api/auth/me")).status_code == 401
