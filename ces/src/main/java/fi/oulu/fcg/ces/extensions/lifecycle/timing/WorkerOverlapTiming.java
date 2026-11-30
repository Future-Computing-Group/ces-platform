package fi.oulu.fcg.ces.extensions.lifecycle.timing;
/**
 * Selected V6 tuple, its applicability metadata and the simulated command
 * receipt. Receipt and start offsets are relative to send start. The event
 * COMMAND_RECEIVED fills the absolute receipt timestamp.
 */
public record WorkerOverlapTiming(String category, int sample, double receiptOffset,
        double preparation, double startOffset, double commandReceived, String applicability, double normalizedDistance) {
    public WorkerOverlapTiming(String category,int sample,double receiptOffset,double preparation,double startOffset,double commandReceived) {
        this(category,sample,receiptOffset,preparation,startOffset,commandReceived,"STRICT",0.);
    }
    // Convert the scheduled receipt offset into the observed simulation timestamp once.
    public WorkerOverlapTiming received(double at) {
        if(Double.isFinite(commandReceived)) throw new IllegalStateException("Duplicate command receipt");
        return new WorkerOverlapTiming(category,sample,receiptOffset,preparation,startOffset,at,applicability,normalizedDistance);
    }
}
