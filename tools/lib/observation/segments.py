"""Window-local boundary correlation. Raw identifiers never leave this module."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Boundary:
    representation: str = ''
    identity: str = ''
    trigger: str = ''
    before: int | None = None
    after: int | None = None


class Boundaries:
    def __init__(self, flow, counts, supported):
        self.flow = flow
        self.counts = counts
        self.previous = ''
        self.by_id = {}
        self.summaries = {}
        self.markers = {}
        if not supported:
            flow.compaction_status = 'unsupported'

    def consume(self, index, row):
        previous,self.previous = self.previous,''
        if row[0]=='compact_summary':
            parent,identity = row[1:]
            if identity and identity in self.summaries:
                if self.summaries[identity]!=parent:
                    self.counts['conflicting_summaries'] += 1
                return True
            if identity:
                self.summaries[identity] = parent
            entry = self.by_id.get(parent)
            if not entry:
                self.counts['orphan_summaries'] += 1
            elif 'summary_event' in entry:
                self.counts['conflicting_summaries'] += 1
            else:
                entry['summary_event'] = index
                self.counts['linked_summaries'] += 1
            return True
        if row[0]!='compaction':
            return False
        marker = row[1]
        # Only adapters declaring alternate representations use adjacent pairing.
        if previous and marker.representation and previous != marker.representation:
            return True
        self.previous = marker.representation
        if marker.identity and marker.identity in self.by_id:
            if self.markers[marker.identity]!=marker:
                self.counts['conflicting_boundaries'] += 1
            return True
        self.flow.compact(index)
        entry = self.flow.compactions[-1]
        if marker.identity:
            self.by_id[marker.identity] = entry
            self.markers[marker.identity] = marker
        self.counts['boundaries'] += 1
        if marker.trigger:
            entry['trigger'] = marker.trigger
        self.counts[marker.trigger or 'unknown'] += 1
        before,after = marker.before,marker.after
        if type(before) is int and type(after) is int and 0 < after < before:
            entry.update(pre_tokens=before,post_tokens=after)
            self.counts['token_pairs'] += 1
            self.counts['pre_tokens'] += before
            self.counts['post_tokens'] += after
        else:
            self.counts['tokens_unavailable'] += 1
        return True
