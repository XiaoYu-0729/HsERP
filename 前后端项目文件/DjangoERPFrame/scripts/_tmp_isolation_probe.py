import json, os, sys
sys.path.insert(0, '.')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')
import django; django.setup()
from django.core.cache import cache
from django.test import Client
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.accounts.models import User
from apps.filestore import scopes


def login(client, u, p):
    data = json.loads(client.get('/api/auth/captcha/').content)['data']
    code = cache.get(f"auth:captcha:{data['captchaId']}")
    res = json.loads(client.post('/api/auth/login/', data=json.dumps({
        'username': u, 'password': p, 'captchaId': data['captchaId'], 'captchaCode': code,
    }), content_type='application/json').content)
    return res


admin = User.objects.get(username='admin')
c_a = Client()
r = login(c_a, 'admin', 'Admin123456')
auth_a = {'HTTP_AUTHORIZATION': f'Bearer {r["data"]["accessToken"]}'}

# 管理员个人文件里放一个标记文件
up = json.loads(c_a.post('/api/files/upload/', data={
    'path': '', 'scope': 'personal',
    'files': SimpleUploadedFile('admin-secret.txt', b'only admin', content_type='text/plain'),
}, **auth_a).content)
print('admin upload:', up.get('code'))

# 建一个普通用户（走 register，会同步建个人目录）
from apps.accounts import services as account_services
try:
    u = account_services.register({'username': 'qa_iso', 'nickname': '隔离测试', 'role': 'user', 'enterpriseId': admin.enterprise_id}, actor=admin)
    print('created user:', u.username, u.id)
except Exception as exc:
    print('create failed:', exc)

qa = User.objects.get(username='qa_iso')
print('admin id:', admin.id, 'personal:', scopes.scope_root(admin, 'personal'))
print('qa    id:', qa.id, 'personal:', scopes.scope_root(qa, 'personal'))
print('same dir?', scopes.scope_root(admin, 'personal') == scopes.scope_root(qa, 'personal'))

# 用脚本直接改密码后登录（首次登录要改密，这里走服务端直接设）
qa.set_password('QaIsolation123'); qa.must_change_password = False; qa.save()
c_q = Client()
rq = login(c_q, 'qa_iso', 'QaIsolation123')
print('qa login:', rq.get('code'), rq.get('msg'))
auth_q = {'HTTP_AUTHORIZATION': f'Bearer {rq["data"]["accessToken"]}'}
lst = json.loads(c_q.get('/api/files/list/', {'scope': 'personal'}, **auth_q).content)
print('qa 看到:', [e['name'] for e in (lst.get('data') or {}).get('entries', [])])
scope_q = json.loads(c_q.get('/api/files/scope/', {'scope': 'personal'}, **auth_q).content)
print('qa rootPath:', (scope_q.get('data') or {}).get('rootPath'))
