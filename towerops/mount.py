"""Reservations and physical attachment generations."""
from .capacity import exceed, groups, load, reconcile, weather, covers
from .store import Reject, decision, encode, instant, integer

# 入账凭据粒度：值班室选定整组证据结算。一批离塔照片共同作为一批拆离的凭据，
# 凡在批次每种同时成立的解释中都被见证的开工单即予结清；照片与开工单的逐一
# 对应在唯一确定前不写死，留在批次账上由补证细化，已结清的拆离不重复入账。
OFFLOAD_GRANULARITY = 'group'


def request(s, c):
    bracket = s.get('bracket', c['bracket'])
    segment = s.get('segment', bracket['segment'])
    action = c['action']
    if action not in ('install', 'replace', 'remove'):
        raise ValueError('invalid attachment action')
    if action != 'install':
        target = s.expect('device', c['target'], c['target_revision'])
        if target['state'] == 'removed' or target['bracket'] != bracket['id'] or target['operator'] != c['operator']:
            raise Reject('TARGET_MISMATCH', [target['id'], bracket['id']])
    weight = integer(c.get('weight', 0))
    area = integer(c.get('area', 0))
    shares = {group: weight * percentage // 100 for group, percentage in bracket['cable_percent'].items()}
    if sum(shares.values()) != weight:
        raise Reject('CABLE_SHARE_MISMATCH', [bracket['id']], shares=shares, weight=weight)
    if c.get('segment', segment['id']) != segment['id'] or c.get('aspect', bracket['aspect']) != bracket['aspect']:
        raise Reject('BRACKET_LOCATION_MISMATCH', [bracket['id']])
    item = s.new('request', c['id'], dict(action=action, target=c.get('target'), bracket=bracket['id'],
                 segment=segment['id'], group=segment['group'], aspect=bracket['aspect'],
                 area=area, weight=weight, shares=shares, work_order=c['work_order'], device=c['device'],
                 operator=c['operator'], applicant=c['actor'], state='requested', reserved=False))
    return decision(evidence=[bracket['id'], segment['id']], object=item)


def reserve(s, c):
    r = s.expect('request', c['request'], c['revision'])
    if r['state'] not in ('requested', 'held') or any(o['request'] == r['id'] and o['state'] == 'open' for o in s.all('start')):
        raise Reject('REQUEST_NOT_RESERVABLE', [r['id']])
    until = instant(c['until'])
    if not s.now < until or c['at'] < s.now:
        raise Reject('AUTHORIZATION_WINDOW', [r['id']])
    if r['action'] != 'install':
        target = s.get('device', r['target'])
        if target['state'] == 'removed':
            raise Reject('TARGET_REMOVED', [target['id']])
    capacity, evidence = load(s, c['at'], r if r['action'] != 'remove' else None)
    failures = {}
    for group in sorted(groups(r)):
        row = capacity[group]
        evidence += row['evidence']
        if row['limit'] is None:
            failures[group] = 'BASELINE_MISSING'
        elif r['action'] != 'remove' and exceed(row):
            total = [a + b for a, b in zip(row['actual'], row['reserved'])]
            failures[group] = 'DEFECT_LIMIT' if any(l < b and t > l for t,l,b in zip(total,row['limit'],row['base'])) else 'CAPACITY_EXCEEDED'
    if failures:
        raise Reject(next(iter(failures.values())), evidence, failures=failures, capacity=capacity)
    p = s.new('mount_permit', c['id'], {'request':r['id'], 'state':'active', 'from':c['at'],
                                      'until':until, 'evidence':sorted(set(evidence))})
    r = s.put('request', r['id'], dict(r, reserved=r['action'] != 'remove', state='reserved', permit=p['id']))
    return decision(evidence=evidence, object=r, permit=p, capacity=capacity)


def authorization(s, r, permit, at):
    p = s.get('mount_permit', permit)
    if r.get('permit') != permit or r['state'] != 'reserved' or p['state'] != 'active' or not covers(p, at):
        raise Reject('INSTALL_PERMIT_INACTIVE', [r['id'], permit, *p['evidence'], *r.get('evidence', [])])
    capacity, evidence = load(s, at)
    for group in groups(r):
        row = capacity[group]
        if row['limit'] is None or (r['action'] != 'remove' and exceed(row)):
            raise Reject('INSTALL_CAPACITY_CHANGED', [permit, *evidence, *row['evidence']])
    return p


def start(s, c):
    from .crew import work_authorization
    r = s.expect('request', c['request'], c['revision'])
    if c['at'] < s.now:
        raise Reject('BACKDATED_AUTHORIZATION', [r['id']])
    p = authorization(s, r, c['permit'], c['at'])
    crew = s.expect('job', c['job'], c['job_revision'])
    evidence = work_authorization(s, crew, c['actor'], c['at'], r['id'], p['id'])
    if any(o['request'] == r['id'] and o['state'] == 'open' for o in s.all('start')):
        raise Reject('START_ALREADY_OPEN', [r['id']])
    generation = (r['target'] if r['action'] == 'remove' else c['generation'])
    if r['action'] != 'remove' and (any(o['generation'] == generation and o['action'] != 'remove' for o in s.all('start'))
                                   or any(d['id'] == generation for d in s.all('device'))):
        raise Reject('GENERATION_USED', [generation])
    o = s.new('start', c['id'], dict(request=r['id'], generation=generation, action=r['action'],
              bracket=r['bracket'], job=crew['id'], permit=p['id'], actor=c['actor'], at=c['at'],
              state='open', evidence=sorted(set([*evidence, *p['evidence'], p['id'], crew['id']]))))
    return decision(evidence=o['evidence'], object=o)


def config(s, device, state, receipt):
    bracket = s.get('bracket', device['bracket'])
    key = receipt['id']
    mounted = {d['id']:d['state'] for d in s.all('device') if d['bracket'] == bracket['id'] and d['state'] != 'removed'}
    if state == 'removed':
        mounted.pop(device['id'], None)
    else:
        mounted[device['id']] = state
    s.new('config', key, dict(previous=bracket.get('config'), bracket=bracket['id'], generation=device['id'],
                              state=state, mounted=mounted, at=receipt['at'], evidence=[receipt['evidence_id']]))
    s.put('bracket', bracket['id'], dict(bracket, config=key))
    return s.put('device', device['id'], dict(device, state=state, config=key))


def apply_acceptance(s, rec, device):
    if rec['at'] < device['fixed_at'] or device['state'] != 'fixed':
        reason = 'OCCURRENCE_ORDER' if rec['at'] < device['fixed_at'] else 'DEVICE_NOT_FIXED'
        s.put('receipt', rec['id'], dict(rec, state='isolated', reason=reason))
        return reason
    config(s, device, 'accepted', rec)
    s.put('receipt', rec['id'], dict(rec, state='applied', reason='OK'))
    return 'OK'


def offload_locks(s, exclude=None):
    """Detach work orders reserved by still-pending offload batches."""
    locked = {}
    for batch in s.all('offload_batch'):
        if batch['id'] == exclude or batch['state'] != 'open':
            continue
        for record in batch['records'].values():
            for start in record['candidates']:
                if start not in batch['settled']:
                    locked.setdefault(start, batch['id'])
    return locked


def settle_start(s, rec, o):
    s.put('start', o['id'], dict(o, state='settled'))
    for pending in s.all('receipt'):
        if pending['start'] == o['id'] and pending['id'] != rec['id'] and pending['state'] == 'pending':
            s.put('receipt', pending['id'], dict(pending, state='isolated', reason='START_SETTLED'))


def complete_request(s, rec, r, o, withdrawn=False):
    s.put('request', r['id'], dict(r, state='withdrawn' if withdrawn else 'completed', reserved=False))
    permit = s.get('mount_permit', o['permit'])
    s.put('mount_permit', permit['id'], dict(permit, state='settled'))
    return s.put('receipt', rec['id'], dict(rec, state='applied', reason='OK'))


def receipt(s, c):
    o = s.get('start', c['start'])
    r = s.get('request', o['request'])
    if c['action'] not in ('fix','accept','detach','not-installed'):
        raise ValueError('invalid receipt action')
    if not isinstance(c['evidence'], str) or not c['evidence']:
        raise ValueError('receipt evidence required')
    rec = s.new('receipt', c['id'], dict(start=o['id'], generation=c['generation'], bracket=c['bracket'],
                at=c['at'], action=c['action'], actor=c['actor'], evidence_id=c['evidence'], state='pending'))
    evidence = [o['id'], c['evidence'], *o['evidence']]
    reason = None
    if (c['generation'], c['bracket']) != (o['generation'], o['bracket']):
        reason = 'RECEIPT_TARGET_MISMATCH'
    elif c['at'] < o['at']:
        reason = 'OCCURRENCE_ORDER'
    elif (o['action'] == 'remove') != (c['action'] == 'detach'):
        reason = 'RECEIPT_ACTION_MISMATCH'
    elif o['state'] != 'open' and not (o['state'] == 'fixed' and c['action'] == 'accept'):
        reason = 'START_SETTLED'
    elif c['action'] == 'detach' and o['id'] in offload_locks(s):
        reason = 'OFFLOAD_BATCH_PENDING'
    if reason:
        obj = s.put('receipt', rec['id'], dict(rec, state='isolated', reason=reason))
        return decision(reason, evidence, object=obj)
    action = c['action']
    if action == 'accept':
        if o['state'] == 'fixed':
            reason = apply_acceptance(s, rec, s.get('device', o['generation']))
            return decision(reason, evidence, object=s.get('receipt', rec['id']))
        return decision(evidence=evidence, object=rec)
    if action == 'fix':
        permit = s.get('mount_permit', o['permit'])
        job = s.get('job', o['job'])
        device = config(s, dict(r, id=o['generation'], fixed_at=rec['at'],
                        stop_pending=(permit['state'] != 'active' or job['state'] != 'active' or
                                      not covers(permit, s.now) or not covers(job, s.now))), 'fixed', rec)
        s.put('start', o['id'], dict(o, state='fixed'))
        for pending in sorted(s.all('receipt'), key=lambda x: (x['at'],x['revision'],x['id'])):
            if pending['start'] == o['id'] and pending['action'] == 'accept' and pending['state'] == 'pending':
                apply_acceptance(s, pending, s.get('device', device['id']))
        from .structure import sync_responsibilities
        sync_responsibilities(s)
    if action == 'detach':
        target = s.get('device', o['generation'])
        if target['state'] == 'removed' or target['bracket'] != o['bracket'] or c['at'] < target['fixed_at']:
            obj = s.put('receipt', rec['id'], dict(rec, state='isolated', reason='DETACH_TARGET_INVALID'))
            return decision('DETACH_TARGET_INVALID', evidence, object=obj)
        config(s, target, 'removed', rec)
        from .structure import sync_responsibilities
        sync_responsibilities(s)
    if action != 'fix':
        settle_start(s, rec, o)
    obj = complete_request(s, rec, r, o, withdrawn=action == 'not-installed')
    return decision(evidence=evidence, object=obj, capacity=reconcile(s, rec['id']))


def withdraw(s, c):
    r = s.expect('request', c['request'], c['revision'])
    if r['applicant'] != c['actor'] or r['state'] in ('completed','withdrawn'):
        raise Reject('WITHDRAW_NOT_ALLOWED', [r['id']])
    open_starts = [o['id'] for o in s.all('start') if o['request'] == r['id'] and o['state'] == 'open']
    obj = s.put('request', r['id'], dict(r, state='withdrawn', reserved=bool(open_starts) and r['reserved']))
    if r.get('permit'):
        p = s.get('mount_permit', r['permit'])
        s.put('mount_permit', p['id'], dict(p, state='withdrawn'))
    return decision(evidence=[r['id'], *open_starts], object=obj, capacity=reconcile(s, c['id']))


def matching(records, candidates, dropped=()):
    """One assignment of every record to a distinct candidate work order, or None."""
    dropped = set(dropped)
    owner = {}

    def augment(evidence, seen):
        for start in candidates[evidence]:
            if start in dropped or start in seen:
                continue
            seen.add(start)
            if start not in owner or augment(owner[start], seen):
                owner[start] = evidence
                return True
        return False

    for evidence in records:
        if not augment(evidence, set()):
            return None
    return {evidence: start for start, evidence in owner.items()}


def interpretation(records, candidates):
    """Work orders witnessed in every valid interpretation, and each record's viable targets."""
    if matching(records, candidates) is None:
        return None
    orders = sorted({start for starts in candidates.values() for start in starts})
    essential = {start for start in orders if matching(records, candidates, dropped=[start]) is None}
    viable = {}
    for evidence in records:
        rest = [other for other in records if other != evidence]
        viable[evidence] = sorted(start for start in candidates[evidence]
                                  if matching(rest, candidates, dropped=[start]) is not None)
    return essential, viable


def settle_essential(s, batch, essential, settled, records, viable, actor):
    """Settle every work order the batch proves off-tower that is not settled yet."""
    receipts = {}
    for start in sorted(essential):
        if start in settled:
            continue
        o = s.get('start', start)
        r = s.get('request', o['request'])
        target = s.get('device', o['generation'])
        voucher = sorted(e for e in records if start in viable[e])
        rec = s.new('receipt', encode([batch, start]),
                    dict(start=o['id'], generation=o['generation'], bracket=o['bracket'],
                         at=max(records[e]['at'] for e in voucher), action='detach', actor=actor,
                         evidence_id=batch, state='pending', batch=batch, evidence_group=voucher,
                         attributed_evidence=voucher[0] if len(voucher) == 1 else None))
        config(s, target, 'removed', rec)
        settle_start(s, rec, o)
        receipts[start] = complete_request(s, rec, r, o)['id']
        settled[start] = receipts[start]
    if receipts:
        from .structure import sync_responsibilities
        sync_responsibilities(s)
    return receipts


def refresh_receipts(s, settled, records, viable):
    """Refine evidence attribution on already-settled detach receipts."""
    for start, key in settled.items():
        voucher = sorted(e for e in records if start in viable[e])
        attributed = voucher[0] if len(voucher) == 1 else None
        rec = s.get('receipt', key)
        if rec['evidence_group'] != voucher or rec['attributed_evidence'] != attributed:
            s.put('receipt', key, dict(rec, evidence_group=voucher, attributed_evidence=attributed))


def settle_batch(s, c, key, batch, records):
    evidence_ids = sorted(records)
    analysis = interpretation(evidence_ids, {e: records[e]['candidates'] for e in evidence_ids})
    if analysis is None:
        raise Reject('OFFLOAD_INTERPRETATION_CONFLICT', [key, *evidence_ids])
    essential, viable = analysis
    settled = dict(batch['settled']) if batch else {}
    receipts = settle_essential(s, key, essential, settled, records, viable, c['actor'])
    refresh_receipts(s, settled, records, viable)
    attribution = {e: viable[e][0] for e in evidence_ids if len(viable[e]) == 1}
    state = 'attributed' if len(attribution) == len(evidence_ids) else 'open'
    body = dict(granularity=OFFLOAD_GRANULARITY, state=state, records=records, settled=settled,
                attribution=attribution,
                evidence=sorted(set(evidence_ids) | set(settled.values()) |
                                {start for record in records.values() for start in record['candidates']}))
    obj = s.new('offload_batch', key, body) if batch is None else s.put('offload_batch', key, dict(batch, **body))
    return decision(evidence=[key, *evidence_ids, *settled, *settled.values()], object=obj,
                    granularity=OFFLOAD_GRANULARITY, settled=receipts, attribution=attribution,
                    pending=[e for e in evidence_ids if e not in attribution],
                    capacity=reconcile(s, c['id']) if receipts else None)


def offload(s, c):
    key = c.get('batch', c['id'])
    incoming = c.get('records')
    if not isinstance(incoming, list) or not incoming:
        raise ValueError('offload records required')
    batches = {b['id']: b for b in s.all('offload_batch')}
    batch = batches.get(key)
    consumed = {e for b in batches.values() for e in b['records']}
    locked = offload_locks(s, exclude=key)
    records = dict(batch['records']) if batch else {}
    for record in incoming:
        evidence = record.get('evidence')
        if not isinstance(evidence, str) or not evidence:
            raise ValueError('record evidence required')
        if evidence in consumed or evidence in records:
            raise Reject('OFFLOAD_EVIDENCE_CONSUMED', [evidence, key])
        at = instant(record['at'])
        candidates = record.get('candidates')
        if not isinstance(candidates, list) or not candidates or len(set(candidates)) != len(candidates):
            raise ValueError('record candidates required')
        for start in candidates:
            o = s.get('start', start)
            if o['action'] != 'remove' or o['state'] != 'open':
                raise Reject('OFFLOAD_START_NOT_SETTLEABLE', [start, key])
            if start in locked:
                raise Reject('OFFLOAD_START_LOCKED', [start, locked[start], key])
            if at < o['at']:
                raise Reject('OCCURRENCE_ORDER', [start, o['id']])
            device = s.get('device', o['generation'])
            if device['state'] == 'removed' or device['bracket'] != o['bracket'] or at < device['fixed_at']:
                raise Reject('DETACH_TARGET_INVALID', [start, device['id']])
        records[evidence] = dict(at=at, candidates=sorted(candidates))
    return settle_batch(s, c, key, batch, records)


def attest(s, c):
    key = c.get('batch', c['id'])
    batch = s.get('offload_batch', key)
    narrows = c.get('narrow')
    if not isinstance(narrows, dict) or not narrows:
        raise ValueError('attest narrow required')
    records = {e: dict(record) for e, record in batch['records'].items()}
    for evidence, candidates in narrows.items():
        if evidence not in records:
            raise Reject('OFFLOAD_EVIDENCE_UNKNOWN', [evidence, key])
        current = records[evidence]['candidates']
        if not isinstance(candidates, list) or not candidates or not set(candidates) < set(current):
            raise Reject('OFFLOAD_NARROW_INVALID', [evidence, *current])
        records[evidence]['candidates'] = sorted(set(candidates))
    return settle_batch(s, c, key, batch, records)
