package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.*;
import java.util.Set;

/**
 * Collector bookkeeping for a ready-result snapshot. Setup precedes its first
 * receive, between-result handling precedes each later receive, and turnaround
 * follows its last verified release. Queue waiting emerges from the event order.
 */
record WorkerCollectorProfile(WorkerControlDelay setup, WorkerControlDelay between, WorkerControlDelay turnaround) {
    // These costs surround receipt. Receive and verification have separate parameters.
    static WorkerCollectorProfile parse(JsonObject o) {
        if(o==null || !o.keySet().equals(Set.of("setup","between","turnaround")))
            throw new IllegalArgumentException("Collector setup/between/turnaround required");
        return new WorkerCollectorProfile(WorkerControlDelay.parse(o.get("setup")),
            WorkerControlDelay.parse(o.get("between")),WorkerControlDelay.parse(o.get("turnaround")));
    }
}
