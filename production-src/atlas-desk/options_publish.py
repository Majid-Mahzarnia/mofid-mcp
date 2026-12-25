import sys,pwd,os
sys.path.insert(0,'/opt/mofid-agent')
from options_relay import relay
os.umask(0o027)
relay('/home/mofid-agent/refresh','/var/lib/atlas-desk-input',worker_owner=pwd.getpwnam('mofid-agent').pw_uid,publisher_owner=0)
