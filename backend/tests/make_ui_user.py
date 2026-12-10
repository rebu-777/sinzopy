import sys, json
sys.path.insert(0, "/app/backend/tests")
from conftest import API, ADMIN, login, bearer
a = bearer(login(**ADMIN).json()["token"])
name = sys.argv[1]
r = a.post(f"{API}/admin/users", json={"full_name": "TEST_UI User", "username": name, "email": f"{name}@example.com",
                                       "mobile": "9876500000", "password": "Initial123", "must_change_password": True})
print(r.status_code, json.dumps(r.json())[:200])
