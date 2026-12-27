import json, re
tpl=open('src/app_template.html',encoding='utf-8').read()
ec=open('src/eventcodes.js',encoding='utf-8').read()
m=re.search(r'window\.EVENT_CODES\s*=\s*(\{.*\})\s*;\s*$', ec, re.S)
assert m, "EVENT_CODES not found"
vb=json.dumps(json.load(open('data/family.json',encoding='utf-8')), separators=(',',':'))
out=tpl.replace('/*__EVENT_CODES__*/{}', m.group(1)).replace('/*__VB_DATA__*/[]', vb)
assert '__EVENT_CODES__' not in out and '__VB_DATA__' not in out, "placeholder leak"
open('index.html','w',encoding='utf-8').write(out)
print("built index.html:", len(out.encode()), "bytes")
