import os, django, json
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')
django.setup()

from django.test import Client
from django.core.cache import cache
from django.db import connection
from apps.accounts import services
from apps.accounts.models import User, Role
from apps.menus.models import RoleMenu

admin = User.objects.filter(role='superuser').first()
with connection.cursor() as c:
    c.execute("DELETE FROM T_ACCOUNT_USER WHERE username LIKE 'qa_500[_]%'")
Role.objects.filter(code='qa_500_role').delete()

u = services.register({"username": "qa_500_a", "nickname": "只读", "password": "Qa123456",
                       "confirmPassword": "Qa123456", "role": "user",
                       "enterpriseId": admin.enterprise_id}, actor=admin)

cl = Client()
data = cl.get("/api/auth/captcha/").json()["data"]
cid = data["captchaId"]
code = cache.get(f"auth:captcha:{cid}")
r = cl.post("/api/auth/login/", data=json.dumps({"username": "qa_500_a", "password": "Qa123456",
                                                 "captchaId": cid, "captchaCode": code}),
            content_type="application/json").json()
print("login:", r["code"])
tok = r["data"]["accessToken"]

# 建一个只读角色并绑定
role = Role.objects.create(name="只读500", code="qa_500_role", enterprise_id="ERP-DEMO",
                           kind="role", menu_scope="all", actions="")
u.custom_role = role
u.save(update_fields=["custom_role"])

resp = cl.post("/api/departments/", data=json.dumps({"number": "QA500-1", "name": "越权部门"}),
               content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {tok}")
print("status:", resp.status_code)
try:
    print("body:", resp.json())
except Exception:
    print("body(raw):", resp.content[:300])

with connection.cursor() as c:
    c.execute("DELETE FROM T_ACCOUNT_USER WHERE username LIKE 'qa_500[_]%'")
Role.objects.filter(code="qa_500_role").delete()
print("cleaned")
