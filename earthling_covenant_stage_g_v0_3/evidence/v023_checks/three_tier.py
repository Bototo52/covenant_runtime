from fractions import Fraction as F
from types import SimpleNamespace
from stage_f.orders import Orders,Standing
from stage_f.coupling import preservation_fill
a,b=('A','a'),('B','b')
paths={'A':('A','child','mid','root'),'B':('B','mid','root'),'child':('child','mid','root'),'mid':('mid','root'),'root':('root',)}
inside={'child':[a],'mid':[a,b],'root':[a,b]}
auto={a:F(1),b:F(1)}
def divide(asks,spent,kept):
    return preservation_fill(asks,(),[(list(asks),F(2)-sum(spent.values())-sum(kept.values()))])
def claim(n,t):
    return Standing(SimpleNamespace(order_id=n,exception=True,loss_id='L'),t,t)
for mid in [False,True]:
    solver=Orders(paths,inside,auto,(),auto,divide,{},{'child':F(1,2),'mid':F(2),'root':F(2)},lambda *_:F(1))
    orders={'root':claim('root',{a:F(1),b:F(1,2)}),'child':claim('child',{a:F(1,2)})}
    if mid:orders['mid']=claim('mid',{a:F(3,4),b:F(3,4)})
    result=solver.settle(orders,{})
    print('with mid',mid,'protections',solver.protections,'applied',result.applied, 'paid',result.paid, 'aside',result.aside)
