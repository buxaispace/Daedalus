import ast, re, sys, os
from typing import List, Tuple
here=os.path.dirname(os.path.abspath(__file__)); src=open(os.path.join(here,"..","main.py")).read(); tree=ast.parse(src)
want={"html_static_lint","add_three_importmap","_PLACEHOLDER_IMG_RE","THREE_PIN","THREE_IMPORTMAP"}
ns={"re":re,"List":List,"Tuple":Tuple}
for n in tree.body:
    nm=getattr(n,"name",None) or (n.targets[0].id if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) else None)
    if nm in want: exec(compile(ast.Module([n],[]),"m","exec"),ns)
lint=ns["html_static_lint"];fix=lambda h: ns["add_three_importmap"]("",h)
u=open(os.path.join(here,"user_blank.html")).read()
a=lint(u); print("user file lint:",a); assert any("importmap" in x for x in a)
f=fix(u); assert 'type="importmap"' in f and "three@0.152.2/build" in f; assert not any("importmap" in x for x in lint(f)); assert fix(f)==f
for n in ("solar_fixed.html","s_2d.html"):
    t=open(os.path.join(here,n)).read(); assert fix(t)==t; print(n,"lint:",lint(t))
b=lint(open(os.path.join(here,"solar_broken.html")).read()); print("broken solar lint:",b); assert b
open(os.path.join(here,"user_fixed.html"),"w").write(f); print("PASS")
