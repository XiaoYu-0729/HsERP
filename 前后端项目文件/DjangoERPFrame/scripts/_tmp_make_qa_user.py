"""临时：造一个用于「换账号隔离」验证的普通管理员账号。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django; django.setup()
from apps.accounts.models import User

User.objects.filter(username="qa_ai_iso").delete()
u = User(username="qa_ai_iso", nickname="隔离验证账号", role="admin", enterprise_id="ERP-DEMO",
         must_change_password=False, work_status="active")
u.set_password("QaAi123456")
u.save()
print("created:", u.username, u.id, u.role, u.enterprise_id)
