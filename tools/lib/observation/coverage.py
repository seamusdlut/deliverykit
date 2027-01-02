"""Host-independent, additive counters. Never expose call IDs, paths or output."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from .workflow import failure_kind


@dataclass(frozen=True)
class Result:
    success: bool | None
    source: str
    reason: str = ''
    conflict: bool = False
    layer: str = "unknown"


def outcome(success):
    return {True:'ok',False:'failed',None:'unknown'}[success]


def combine(reports):
    total = empty()
    for report in reports:
        for key,value in report.items():
            if key in ('by_tool','recoveries','retry_outcomes','write_context','shell_context'):
                for category,counts in value.items():
                    total[key][category].update(counts)
            elif isinstance(value,dict):
                total[key].update(value)
            else:
                total[key] += value
    return total


def empty():
    return dict(host_streaks=Counter(),compaction=Counter(),skill_repeats=Counter(),files=Counter(),write_context=defaultdict(Counter),
                shell_context=defaultdict(Counter),sessions=0,sessions_with_user_input=0,sessions_with_gaps=0,event_gaps=0,
                tool_calls=0,matched_results=0,unknown_results=0,pending=0,unclassified_calls=0,
                overlapping_write_failures=0,unmatched_results=0,conflicts=0,by_tool=defaultdict(Counter),sources=Counter(),
                retry_outcomes=defaultdict(Counter),failure_kinds=Counter(),failure_layers=Counter(),recoveries=defaultdict(Counter))


@dataclass
class Failure:
    reason: str
    read: str = 'no_read'
    reread: str = ''


@dataclass
class Call:
    kind: str
    target: str | None
    segment: int
    context: str = ''
    reread: str = ''
    concurrent: bool = False
    recovery: str | None = None
    after: Failure | None = None


class Coverage:
    def __init__(self):
        self.data = empty()
        self.calls = {}
        self.failed_targets = {}
        self.reads = {}
        self.active = defaultdict(dict)
        self.last_writes = {}

    def call(self, ident, kind, target, segment):
        data = self.data
        data['tool_calls'] += 1
        data['unclassified_calls'] += int(kind=='unclassified_calls')
        data['by_tool'][kind]['calls'] += 1
        call = self.calls[ident] = Call(kind,target,segment)
        phase = 'initial' if segment==1 else 'after'
        if kind=='shell_calls':
            call.context = phase
        if target and kind=='write_attempts':
            read = self.reads.get(target)
            relation = 'none'
            if read:
                relation = ('same' if read[0]==segment else 'cross') + '/' + read[1]
            call.context = phase + '/' + relation
            active = self.active[target]
            if active:
                call.concurrent = True
                next(iter(active.values())).concurrent = True
            active[ident] = call
            if target in self.last_writes:
                data['files']['same_segment_writes' if self.last_writes[target]==segment
                              else 'cross_segment_writes'] += 1
            self.last_writes[target] = segment
        if kind=='write_attempts' and target in self.failed_targets:
            previous = self.failed_targets.pop(target)
            call.recovery = previous.reason + '/' + previous.read
            call.reread = previous.reread
        if kind=='read_calls':
            # A late read receipt must not satisfy a newer failure.
            call.after = self.failed_targets.get(target)

    def skills(self, flow):
        counts = self.data['skill_repeats']
        for skill in flow.get('skills',[]):
            reads = skill['segment_counts']
            invocations = skill['invocation_segment_counts']
            counts['reads'] += sum(reads.values())
            counts['same_segment_reads'] += skill['same_segment_reloads']
            counts['cross_segment_reads'] += skill['cross_segment_reloads']
            counts['invocations'] += sum(invocations.values())
            counts['same_segment_invocations'] += sum(invocations.values()) - len(invocations)
            counts['cross_segment_invocations'] += max(0,len(invocations)-1)

    def context(self, call, status, reason):
        if not call.context:
            return
        if call.kind=='shell_calls':
            counts = self.data['shell_context'][call.context]
        else:
            overlap = 'overlap' if call.concurrent else 'serial'
            counts = self.data['write_context'][call.context+'/'+overlap]
        counts['calls'] += 1
        counts[status] += 1
        if reason:
            counts[reason+'_failures'] += 1

    def recovery(self, call, status):
        if call.recovery:
            self.data['recoveries'][call.recovery][status] += 1
            if call.reread:
                self.data['files'][call.reread + '_recovery_' + status] += 1

    def result(self, ident, result, output, segment):
        data = self.data
        call = self.calls.pop(ident)
        kind,target = call.kind,call.target
        status = outcome(result.success)
        data['matched_results'] += 1
        data['unknown_results'] += int(result.success is None)
        data['conflicts'] += int(result.conflict)
        data['sources'][result.source] += 1
        data['by_tool'][kind][status] += 1
        self.recovery(call,status)
        if call.after:
            call.after.read = 'read_' + status
            call.after.reread = ''
        if call.segment!=segment:
            data['compaction']['crossing_results'] += 1
        if kind=='write_attempts' and target:
            self.active[target].pop(ident)
        if kind=='read_calls' and target:
            if target in self.reads:
                relation = 'same' if self.reads[target][0]==segment else 'cross'
                data['files'][relation + '_segment_reads'] += 1
                if call.after:
                    call.after.reread = relation
            self.reads[target] = segment,status
        reason = (result.reason or failure_kind(output)) if result.success is False else None
        self.context(call,status,reason)
        if not reason:
            return
        layer = {'assertion':'verification','compile':'verification','arguments':'command',
                 'environment':'environment','not_ready':'environment','access':'access',
                 'transient':'network','fetch':'network'}.get(reason,result.layer)
        data['failure_kinds'][reason] += 1
        data['failure_layers'][layer] += 1
        if kind=='write_attempts' and target:
            if target in self.failed_targets:
                data['overlapping_write_failures'] += 1
            self.failed_targets[target] = Failure(reason)
        return reason

    def report(self, inputs, gaps):
        self.data.update(sessions=1,sessions_with_user_input=int(bool(inputs)),
                         sessions_with_gaps=int(bool(gaps)),event_gaps=gaps,pending=len(self.calls))
        for call in self.calls.values():
            self.context(call,'pending',None)
            self.data['by_tool'][call.kind]['pending'] += 1
            self.recovery(call,'pending')
        return self.data
