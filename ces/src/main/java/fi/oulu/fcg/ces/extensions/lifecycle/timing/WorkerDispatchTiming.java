package fi.oulu.fcg.ces.extensions.lifecycle.timing;
/**
 * Batch position and sampled controller costs. Recent activity age runs from
 * the previous send return to this send start and is absent for the first send.
 * Bookkeeping and the send call are recorded separately.
 */
// Position is zero-based within the selected dispatch batch.
public record WorkerDispatchTiming(int batchSize, int position, double bookkeepingSeconds,
        boolean firstSend, double recentActivitySeconds, String category, double sendSeconds) {}
