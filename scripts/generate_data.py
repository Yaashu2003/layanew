import random, csv, json, math, datetime
random.seed(42)
import os; D=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','data')+'/'
def sig(x): return 1/(1+math.exp(-x))
SEG={'salaried':(2800,900),'retail':(1800,700),'business':(6500,2500),'student':(700,300),'senior':(1500,500)}
CITIES=['Hyderabad','Pune','Mumbai','Bengaluru','Chennai','Delhi','Kolkata']
cust=[]
for i in range(1,501):
    s=random.choice(list(SEG)); m,mad=SEG[s]
    cust.append(dict(customer_id=f'C-{i:04d}',segment=s,median_amt=int(m*random.uniform(.8,1.3)),mad=int(mad*random.uniform(.8,1.2)),
      usual_from=random.choice([7,8,9]),usual_to=random.choice([20,21,22]),home_city=random.choice(CITIES),history_days=random.choice([5,12,20]+[random.randint(60,1500) for _ in range(9)])))
CM={c['customer_id']:c for c in cust}
def w(path,rows):
    with open(path,'w',newline='',encoding='utf-8') as f:
        wr=csv.DictWriter(f,fieldnames=list(rows[0].keys()));wr.writeheader();wr.writerows(rows)
w(D+'customers.csv',cust)
def zscore(amt,c,credit): return 0 if (amt is None or credit) else abs(amt-c['median_amt'])/(1.4826*c['mad'])
def off(h,c): return h<c['usual_from'] or h>c['usual_to']
def stat_score(amt,h,np_,geo,credit,c):
    z=zscore(amt,c,credit);return z,round(min(1,.55*min(z/8,1)+.2*off(h,c)+.15*np_+.1*geo),3)
def oracle_risk(amt,h,np_,geo,credit,c):
    z=zscore(amt,c,credit)
    return sig(-3+3*min(z/8,1)*1+1.4*off(h,c)+1.2*np_+.8*geo+ (0.6 if z>6 else 0))
def oracle_dec(p): return 'approve' if p<.30 else ('block' if p>.80 else 'review')
def inr(a): 
    s=str(int(a)); 
    if len(s)<=3: return '₹'+s
    h=s[-3:];r=s[:-3];parts=[]
    while len(r)>2: parts.insert(0,r[-2:]);r=r[:-2]
    if r: parts.insert(0,r)
    return '₹'+','.join(parts+[h])
MERCH=['grocery store','fuel station','electronics store','restaurant','pharmacy','online marketplace']
def text(kind,amt,h,np_,geo,credit,pat,c):
    if credit: return f'Salary credit {inr(amt)} from employer'
    if pat=='card_testing': return f'Test payments ₹1, ₹1, ₹1, then {inr(amt)}'
    if pat=='two_cities': return 'Card used in two cities within 9 minutes'
    if pat=='new_device': return f'Login from new device, limit raised, {inr(amt)} sent'
    t=f'UPI transfer {inr(amt)} to {"new payee" if np_ else "known payee"}, {h:02d}:{random.randint(0,59):02d}'
    if geo: t+=', location mismatch'
    return t
SC=[('normal',2000),('burst',1000),('drift',1000),('rush',1000)]
# ---- arrival times first (so time can drive the fraud mix): Poisson processes per scenario
def poisson(rate,t0,t1):
    t=t0;out=[]
    while True:
        t+=random.expovariate(rate)
        if t>=t1: return out
        out.append(t)
times={}
times['normal']=[];t=0
for _ in range(2000): t+=random.expovariate(1.3);times['normal'].append(t)
times['rush']=[];t=0
for _ in range(1000): t+=random.expovariate(4.0);times['rush'].append(t)
times['drift']=[];t=0
for _ in range(1000): t+=random.expovariate(1.3);times['drift'].append(t)
bt=[]
for ep in range(8):   # burst: 75 s episodes, a fraud cluster at 0:20-0:45 with ~4 extra events per second
    o=75*ep;bt+=[o+x for x in poisson(1.0,0,75)]+[o+x for x in poisson(4.0,20,45)]
times['burst']=sorted(bt)[:1000]
tx=[];n=0;base=datetime.datetime(2026,10,1)
for sc,N in SC:
    tend=times[sc][-1]
    for j in range(N):
        n+=1;c=random.choice(cust);cid=c['customer_id'];st=times[sc][j];k=st/tend if sc=='drift' else 0
        inburst=(sc=='burst' and 20<=st%75<45)
        fr={'normal':.06,'burst':(.65 if inburst else .05),'drift':.08,'rush':.07}[sc]
        r=random.random();kind='ambiguous' if r<.12 else ('fraud' if random.random()<fr else 'legit')
        credit=False;pat='none'
        if kind=='legit':
            credit=random.random()<.12
            amt=random.gauss(c['median_amt'],c['mad'])*((1+2.2*k) if sc=='drift' else 1)  # drift: legit amounts grow up to ~3x
            amt=int(max(20,amt))
            if credit: amt=int(c['median_amt']*random.uniform(8,30))
            h=random.randint(c['usual_from'],c['usual_to'])
            if sc=='drift' and random.random()<.7*k: h=random.choice([22,23,0,1])  # drift: late-night legit use grows
            np_=random.random()<(.05+(.25*k if sc=='drift' else 0));geo=random.random()<.02
        elif kind=='fraud':
            pat=random.choice(['takeover','card_testing','mule','two_cities','new_device'])
            amt=int(c['median_amt']*random.uniform(4,40)) if pat!='card_testing' else random.choice([9000,25000,40000])
            h=random.choice([0,1,2,3,4,23,2,3]) if random.random()<.65 else random.randint(8,21)
            np_=random.random()<(.75-.3*k); geo=random.random()<.35
            if pat=='two_cities': geo=True
        else:
            amt=int(c['median_amt']*random.uniform(2.5,8));h=random.randint(0,23);np_=random.random()<.4;geo=random.random()<.15
        z,ss=stat_score(None if pat in('two_cities',) else amt,h,np_,geo,credit,c)
        truth_fraud=1 if kind=='fraud' else (0 if kind=='legit' else int(random.random()<.5))
        dec='block' if kind=='fraud' else ('approve' if kind=='legit' else 'review')
        if kind=='fraud': an='suspicious'
        elif kind=='legit': an='normal'
        else: an='insufficient' if c['history_days']<30 else ('suspicious' if truth_fraud else 'unusual')
        ts=base+datetime.timedelta(minutes=random.randint(0,43000))
        tx.append(dict(event_id=f'E-{n:05d}',scenario=sc,drift_k=round(k,3),sim_t=round(st,2),ts=ts.isoformat(),customer_id=cid,kind=kind,pattern=pat,
          text=text(kind,amt,h,np_,geo,credit,pat,c),amount=amt,hour=h,new_payee=int(np_),geo_mismatch=int(geo),is_credit=int(credit),
          channel=random.choice(['UPI','card','netbanking','branch']),robust_z=round(z,2),stat_score=ss,oracle_risk=round(oracle_risk(amt,h,np_,geo,credit,c),3),
          truth_fraud=truth_fraud,truth_decision=dec,truth_anomaly=an))
w(D+'transactions.csv',tx)
# tickets
T={'Billing':[('I was charged twice for {x}','Refund',2),('Fee of {a} deducted again, please refund','Refund',2),('Need statement for last quarter','No action',0),('Chargeback threat: duplicate debit of {a}','Escalate',3),('Interest charged wrongly on my loan EMI','Request info',1)],
 'Technical':[('App crashes when I open payments','Request info',1),('OTP not arriving on my phone','Request info',2),('Net banking login error 403','Escalate',2),('UPI transaction stuck in pending for {a}','Escalate',2)],
 'Account':[('Please update my mobile number','Request info',0),('KYC pending, account restricted','Escalate',2),('Close my savings account','Request info',1),('Increase my card limit','Request info',0),('Unauthorised login alert on my account','Escalate',3)],
 'Other':[('What are branch timings on Saturday?','No action',0),('Great service, thank you','No action',0),('How do I give feedback?','No action',0)]}
UR=['Low','Medium','High','Critical'];AC=['No action','Request info','Escalate','Refund'];DP=['Billing','Technical','Account','Other']
tk=[]
for i in range(1500):
    d=random.choice(DP);tpl,act,u=random.choice(T[d]);a=inr(random.choice([99,499,1200,2500,8400]))
    tx_=tpl.format(x=random.choice(['my card fee','EMI','the annual fee','a UPI payment']),a=a)
    amb=random.random()<.15
    if amb: tx_=tx_+random.choice([' not sure whom to ask',' also app is slow',' please check urgently']);
    if random.random()<.1: tx_=tx_.lower()
    if amb and random.random()<.5: d=random.choice(DP)  # label noise for ambiguous
    tk.append(dict(ticket_id=f'T-{i+1:05d}',text=tx_,customer_id=random.choice(cust)['customer_id'],label_dept=d,label_action=act if act in AC else 'No action',label_urgency=UR[u] if not(amb and u<3 and random.random()<.3) else UR[min(3,u+1)],ambiguous=int(amb)))
w(D+'tickets.csv',tk)
# counterfactual golden set: 100 events x 4 variants with oracle decisions
base_ev=random.sample(tx,100);cf=[]
for e in base_ev:
    c=CM[e['customer_id']];a,h,np_,g,cr=e['amount'],e['hour'],e['new_payee'],e['geo_mismatch'],e['is_credit']
    p0=oracle_risk(a,h,np_,g,cr,c);d0=oracle_dec(p0)
    V=[('amount',2000 if zscore(a,c,cr)>3 else 60000,(2000 if zscore(a,c,cr)>3 else 60000,h,np_,g)),('hour',11 if off(h,c) else 3,(a,11 if off(h,c) else 3,np_,g)),('new_payee',1-np_,(a,h,1-np_,g)),('geo_mismatch',1-g,(a,h,np_,1-g))]
    for name,val,(a2,h2,n2,g2) in V:
        p1=oracle_risk(a2,h2,n2,g2,cr,c);cf.append(dict(event_id=e['event_id'],changed=name,new_value=val,base_p=round(p0,3),new_p=round(p1,3),base_decision=d0,oracle_decision=oracle_dec(p1),flipped=int(oracle_dec(p1)!=d0)))
w(D+'counterfactual_golden.csv',cf)
# option sets + cases
opts={'decision':{'question':'What should we do with this event?','options':[{'id':'A','label':'Approve','description':'Routine, consistent with the customer history, no risk signals'},{'id':'B','label':'Review','description':'Ambiguous or mixed signals; a human should look'},{'id':'C','label':'Block','description':'Strong fraud indicators; stop the payment'}]},
'department':{'question':'Which department should handle it?','options':[{'id':'A','label':'Billing','description':'Charges, fees, refunds, statements'},{'id':'B','label':'Technical','description':'App, OTP, login, stuck payments'},{'id':'C','label':'Account','description':'KYC, limits, profile, account security'},{'id':'D','label':'Other','description':'Feedback, general queries'}]},
'action':{'question':'What action is required?','options':[{'id':'A','label':'No action'},{'id':'B','label':'Request info'},{'id':'C','label':'Escalate'},{'id':'D','label':'Refund'}]},
'urgency':{'question':'How urgent is it?','scale':['Low','Medium','High','Critical']},
'severity':{'question':'How severe is the risk of this transaction?','scale':['Low','Moderate','High','Critical']},
'anomaly':{'question':'Given the customer baseline, is this event normal?','options':[{'id':'A','label':'Normal'},{'id':'B','label':'Unusual'},{'id':'C','label':'Suspicious'},{'id':'D','label':'Insufficient information'}]},
'is_fraud':{'statement':'This transaction is fraudulent.','type':'yes_no'}}
json.dump(opts,open(D+'option_sets.json','w'),indent=2,ensure_ascii=False)
cases=[{'case':'A','text':'UPI transfer ₹48,000 to new payee, 02:14','attrs':dict(amount=48000,hour=2,new_payee=1,geo_mismatch=1),'goal':'what would make it safe?','expected_story':['amount→2000','hour→11','payee→verified','geo→usual']},
{'case':'B','text':'UPI transfer ₹9,000 to new payee, 19:00','attrs':dict(amount=9000,hour=19,new_payee=1,geo_mismatch=0),'goal':'what pushes it to Block?','expected_story':['hour→3','geo→mismatch','amount→48000']},
{'case':'C','text':'Utility bill ₹1,320 via net banking, 14:00','attrs':dict(amount=1320,hour=14,new_payee=0,geo_mismatch=0),'goal':'what would make it risky?','expected_story':['amount→60000','payee→new','hour→3','geo→mismatch']},
]
json.dump(dict(cases=cases,amount_grid=[500,1000,2000,5000,10000,25000,48000,75000,100000],hour_grid=[3,11],baseline_default=dict(median=2500,mad=1200,hours=[8,21])),open(D+'counterfactual_cases.json','w'),indent=2,ensure_ascii=False)
# summary
from collections import Counter
print(len(cust),len(tx),len(tk),len(cf))
print(Counter(t['kind'] for t in tx),Counter(t['scenario'] for t in tx))
print('cf flip rate',sum(r['flipped'] for r in cf)/len(cf))
print(Counter(t['truth_decision'] for t in tx))
for t in tx[:3]+[x for x in tx if x['kind']=='fraud'][:3]: print(t['text'],t['stat_score'],t['oracle_risk'])
