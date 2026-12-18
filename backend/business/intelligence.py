from decimal import Decimal,ROUND_DOWN
import hashlib
import json
import re
from backend.business.models import Opportunity


def terms_hash(opportunity):
    fields=opportunity.model_dump(mode='json')
    for key in ('scenario_views','competition_count','manual_minutes','estimated_processing_seconds','auto_generate','auto_queue_delivery'):
        fields.pop(key,None)
    return hashlib.sha256(json.dumps(fields,sort_keys=True).encode()).hexdigest()


def reward(opportunity,views=None,pool_total=None):
    """Conditional upper-bound arithmetic. Never invent future qualifying views."""
    o=opportunity
    if o.minimum_views is None or views is None:
        return {'gross':None,'net':None,'reason':'Qualifying views or threshold unavailable','guaranteed':False}
    if views<o.minimum_views:
        amount=Decimal(0)
    elif o.reward_model=='cpm' and o.rate_per_1000 is not None:
        amount=Decimal(views)*o.rate_per_1000/1000
    elif o.reward_model=='fixed' and o.fixed_reward is not None:
        amount=o.fixed_reward
    elif o.reward_model=='pool' and o.reward_pool is not None and pool_total and pool_total>=views:
        amount=o.reward_pool*Decimal(views)/Decimal(pool_total)
    else:
        return {'gross':None,'net':None,'reason':'Reward formula or pool denominator unavailable','guaranteed':False}
    for cap in (o.payout_cap,o.remaining_budget):
        if cap is not None:
            amount=min(amount,cap)
    net=amount if o.rate_basis=='creator_net' else amount*(1-o.fee_percent/100) if o.rate_basis=='gross' and o.fee_percent is not None else None
    return {'gross':str(amount.quantize(Decimal('.01'),rounding=ROUND_DOWN)),
        'net':str(net.quantize(Decimal('.01'),rounding=ROUND_DOWN)) if net is not None else None,
        'currency':o.currency,'reason':'Conditional on qualifying views, remaining budget, review and approval','guaranteed':False}


def rank(o,actual=None):
    inputs=[o.rate_per_1000,o.fixed_reward,o.reward_pool,o.remaining_budget,o.minimum_views,o.payout_cap,o.competition_count,o.manual_minutes,o.estimated_processing_seconds]
    coverage=sum(v is not None for v in inputs)/len(inputs)
    points=20*coverage+20*(o.terms_confirmed and o.payout_eligible is True and o.account_eligible is True)
    reasons=['Known-input coverage '+str(round(coverage*100))+'%']
    if o.remaining_budget is not None and o.remaining_budget>0:
        points+=15;reasons.append('Positive confirmed budget' if o.budget_verified else 'Budget reported, not verified')
    if o.competition_count is not None:
        points+=10/(1+o.competition_count/100);reasons.append('Competition measured')
    if o.manual_minutes is not None:
        points+=10/(1+o.manual_minutes/10)
    if o.estimated_processing_seconds is not None:
        points+=10/(1+o.estimated_processing_seconds/120)
    if actual and actual.get('reviewed',0):
        points+=15*actual['approved']/actual['reviewed'];reasons.append('Prior recorded approval rate influences priority')
    return {'score':round(min(100,points),2),'coverage':round(coverage,3),'reasons':reasons,
        'scenario':reward(o,o.scenario_views) if o.scenario_views is not None else None,
        'earning_potential':'unknown' if o.scenario_views is None else 'operator scenario, not a view forecast',
        'currency_comparison':'No cross-currency return comparison without verified FX'}


def rank_group(items):
    """Compare verified unit economics only among opportunities in the same currency and test mode."""
    ranked={};units={};maximum={}
    for key,o,actual in items:
        ranked[key]=rank(o,actual)
        net=None
        if o.reward_model=='cpm' and o.rate_per_1000 is not None and o.budget_verified:
            net=o.rate_per_1000 if o.rate_basis=='creator_net' else o.rate_per_1000*(1-o.fee_percent/100) if o.rate_basis=='gross' and o.fee_percent is not None else None
        elif o.scenario_views is not None:
            value=reward(o,o.scenario_views)['net'];net=Decimal(value) if value is not None else None
        if net is not None:
            # Resource/effort discount uses supplied measurements only; missing cost never becomes free.
            if o.manual_minutes is not None: net/=Decimal(str(1+o.manual_minutes/10))
            if o.estimated_processing_seconds is not None: net/=Decimal(str(1+o.estimated_processing_seconds/120))
            group=(o.currency,o.simulation,'cpm' if o.reward_model=='cpm' else 'scenario',o.scenario_views if o.reward_model!='cpm' else None)
            units[key]=(net,group);maximum[group]=max(maximum.get(group,Decimal(0)),net)
    for key,(net,group) in units.items():
        if maximum[group]>0:
            ranked[key]['score']=round(min(100,ranked[key]['score']+10*float(net/maximum[group])),2)
            ranked[key]['reasons'].append('Relative verified unit reward / supplied effort within same currency and reward basis; not guaranteed income')
    return ranked


def extract_brief(text):
    """Conservative local extraction; omissions and ambiguous facts stay unknown."""
    out={};evidence={}
    rate=re.search(r'(?P<symbol>₹|\$|INR|USD)\s*(?P<rate>\d+(?:\.\d+)?)\s*(?:/|per)\s*(?:1[, ]?000|1k)\s*(?:qualifying\s+|verified\s+)?views',text,re.I)
    if rate:
        out.update(rate_per_1000=rate['rate'],currency='INR' if rate['symbol'] in ('₹','INR') else 'USD',reward_model='cpm')
        evidence['rate_per_1000']=rate.group(0)
    minimum=re.search(r'(?:minimum|min)\s+(?:qualifying\s+|verified\s+)?views\s*[:=]\s*([\d,]+)',text,re.I)
    if minimum:
        out['minimum_views']=int(minimum[1].replace(',',''));evidence['minimum_views']=minimum.group(0)
    for label,field in [('remaining budget','remaining_budget'),('fixed reward','fixed_reward'),('reward pool','reward_pool'),('payout cap','payout_cap')]:
        match=re.search(re.escape(label)+r'\s*[:=]\s*(₹|\$|INR|USD)\s*([\d,]+(?:\.\d+)?)',text,re.I)
        if match:
            currency='INR' if match[1].upper() in ('₹','INR') else 'USD'
            if 'currency' not in out or out['currency']==currency:
                out[field]=match[2].replace(',','');out['currency']=currency;evidence[field]=match[0]
                if field in ('fixed_reward','reward_pool') and 'reward_model' not in out: out['reward_model']='fixed' if field=='fixed_reward' else 'pool'
    for label,field in [('creator countries','countries'),('audience countries','audience_countries')]:
        match=re.search(re.escape(label)+r'[ \t]*[:=][ \t]*((?:[A-Z]{2}|ALL)(?:[ \t]*,[ \t]*(?:[A-Z]{2}|ALL))*)[ \t]*(?:$|[;\n])',text,re.I)
        if match: out[field]=[s.strip().upper() for s in match[1].split(',') if s.strip()];evidence[field]=match[0]
    for label,field in [('editing requirements','editing_requirements'),('account requirements','account_requirements'),('submission requirements','submission_requirements'),('approval requirements','approval_requirements'),('attribution','required_attribution'),('disclosure','required_disclosure')]:
        match=re.search(r'^'+re.escape(label)+r'\s*[:=]\s*([^\n]+)',text,re.I|re.M)
        if match: out[field]=match[1].strip();evidence[field]=match[0]
    deadline=re.search(r'deadline\s*[:=]\s*(\d{4}-\d{2}-\d{2}T[\d:.]+(?:Z|[+-]\d{2}:\d{2}))',text,re.I)
    if deadline:
        out['deadline']=deadline[1];evidence['deadline']=deadline.group(0)
    tags=re.findall(r'(?<!\w)#[\w]+',text)
    if tags:
        out['required_hashtags']=list(dict.fromkeys(tags))[:20]
    platforms=[p for p,pattern in [('youtube',r'YouTube|Shorts'),('instagram',r'Instagram|Reels')] if re.search(pattern,text,re.I)]
    if platforms:
        out['platforms']=platforms
    return {'extracted':out,'evidence':evidence,'review_required':True,'unknown_fields':'All omitted fields remain unknown; extraction does not authorize participation'}
