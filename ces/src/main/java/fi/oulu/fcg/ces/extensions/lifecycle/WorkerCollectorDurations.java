package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.JsonObject;
import java.util.Set;

/**
 * Separate empirical service costs for receipt and verification. The executor
 * holds the collector through both and releases the slot after verification.
 */
record WorkerCollectorDurations(WorkerControlDelay receive, WorkerControlDelay verification) {
    static WorkerCollectorDurations parse(JsonObject value) {
        if(value==null || !value.keySet().equals(Set.of("receive","verification")))
            throw new IllegalArgumentException("Collector durations require receive and verification");
        return new WorkerCollectorDurations(WorkerControlDelay.parse(value.get("receive")),
                WorkerControlDelay.parse(value.get("verification")));
    }
    // Receipt and verification have separate banks and draw identities.
    double sample(boolean receiving,String node,int slot,int task) {
        return (receiving?receive:verification).sample(receiving?"collector-receive":"collector-verification",node+":"+slot,task);
    }
}
