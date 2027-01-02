"""Window-local evidence. Identifiers, targets and arguments stay private."""
from collections import Counter, defaultdict
import hashlib
import json
import re

from .workflow import command_text, object_value, failure_kind


def setup_command(cmd):
    return bool(re.fullmatch(
        r'\s*(?:(?:npm ci|(?:npm|pnpm|yarn) install)(?: --frozen-lockfile)?'
        r'|docker compose (?:start|up -d)|orbctl start)\s*',cmd))


class Activity:
    def __init__(self):
        self.counts = Counter()
        self.first_writer = {}
        self.repeat_events = {}
        self.pending = {}
        self.failures = {}
        self.writes = self.setups = 0
        self.retries = defaultdict(Counter)
        self.retry_reasons = Counter()

    def record_targets(self, index, ident, names):
        # A completion can extend the target list already reported at start.
        for path in names:
            if not isinstance(path,str) or not path:
                continue
            if self.first_writer.setdefault(path,ident) != ident and ident not in self.repeat_events:
                self.counts['repeat_write_targets'] += 1
                self.repeat_events[ident] = index

    def call(self, index, ident, kind, name, args):
        if kind == 'write_attempts' and isinstance(args,dict):
            self.record_targets(index,ident,(args.get('file_path'),))
        setup = False
        if kind == 'shell_calls':
            fields = object_value(args)
            cmd = command_text(fields.get('cmd',fields.get('command')))
            if not cmd or not cmd.strip():
                return
            setup = setup_command(cmd)
        fingerprint = hashlib.sha256(json.dumps([name,args],sort_keys=True).encode()).digest()
        previous = self.failures.pop(fingerprint,None)
        group = None
        if previous is not None:
            self.counts['retries_after_failure'] += 1
            self.retry_reasons[previous[2]] += 1
            wrote = self.writes > previous[0]
            prepared = self.setups > previous[1]
            group = {(True,True):'after_both', (True,False):'after_write',
                     (False,True):'after_setup', (False,False):'unverified'}[wrote,prepared]
        self.pending[ident] = (fingerprint,group,setup)

    def result(self, ident, kind, success, output=None):
        if success is True and kind == 'write_attempts':
            self.writes += 1
        info = self.pending.pop(ident,None)
        if info is None:
            return
        fingerprint,group,setup = info
        if setup and success is True:
            self.setups += 1
        if group:
            self.retries[group][{True:'ok',False:'failed',None:'unknown'}[success]] += 1
        if success is False:
            self.failures[fingerprint] = self.writes,self.setups,failure_kind(output)

    def repeat_context(self, workflow):
        from bisect import bisect_left
        markers = {i:'after_review_receipt' for review in workflow['reviews']
                   for i in review['receipts']}
        for step in workflow['steps']:
            if step['action']=='test' and 'result' in step:
                markers[step['result']] = {'failed':'after_failed_test','ok':'after_passed_test'}.get(
                    step['status'],'unknown_test_result')
        ordered = sorted(markers)
        counts = Counter()
        for index in self.repeat_events.values():
            pos = bisect_left(ordered,index)
            counts[markers[ordered[pos-1]] if pos else 'no_prior_result'] += 1
        return dict(counts)

    def report(self):
        result = {group:counts.copy() for group,counts in self.retries.items()}
        for _,group,_ in self.pending.values():
            if group:
                result.setdefault(group,Counter())['pending'] += 1
        return result
