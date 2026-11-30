package fi.oulu.fcg.ces.extensions.lifecycle.timing;

/**
 * Worker post and notification boundaries plus the collector snapshot that
 * services the result. Effective readiness makes a result eligible for
 * selection. Receive start marks serial receipt. Turnaround is attached to
 * the last result and runs after its slot release.
 */
public record WorkerReturnTiming(double sendStarted, double effectiveReady, double receiveStarted,
        String postCategory, double postSample, int batchId, int batchPosition, int batchSize,
        double selectedAt, double collectorSample, double turnaroundEnd, double turnaroundSample) {
    public WorkerReturnTiming(double send, double ready, double receive) {
        this(send,ready,receive,"PENDING",Double.NaN,-1,-1,0,Double.NaN,Double.NaN,Double.NaN,Double.NaN);
    }
    public static WorkerReturnTiming empty() { return new WorkerReturnTiming(Double.NaN,Double.NaN,Double.NaN); }
    private WorkerReturnTiming copy(double send,double ready,double receive,String category,double post,
            int batch,int pos,int size,double selected,double handling,double turnEnd,double turn) {
        return new WorkerReturnTiming(send,ready,receive,category,post,batch,pos,size,selected,handling,turnEnd,turn);
    }
    public WorkerReturnTiming post(String category,double seconds) { return copy(sendStarted,effectiveReady,receiveStarted,category,seconds,batchId,batchPosition,batchSize,selectedAt,collectorSample,turnaroundEnd,turnaroundSample); }
    public WorkerReturnTiming sent(double t) { return copy(t,effectiveReady,receiveStarted,postCategory,postSample,batchId,batchPosition,batchSize,selectedAt,collectorSample,turnaroundEnd,turnaroundSample); }
    public WorkerReturnTiming ready(double t) { return copy(sendStarted,t,receiveStarted,postCategory,postSample,batchId,batchPosition,batchSize,selectedAt,collectorSample,turnaroundEnd,turnaroundSample); }
    public WorkerReturnTiming receiving(double t) { return copy(sendStarted,effectiveReady,t,postCategory,postSample,batchId,batchPosition,batchSize,selectedAt,collectorSample,turnaroundEnd,turnaroundSample); }
    // Snapshot selection is separate from receive start. The latter includes any setup cost.
    public WorkerReturnTiming selected(int batch,int pos,int size,double t,double seconds) { return copy(sendStarted,effectiveReady,receiveStarted,postCategory,postSample,batch,pos,size,t,seconds,turnaroundEnd,turnaroundSample); }
    public WorkerReturnTiming turnaround(double t,double seconds) { return copy(sendStarted,effectiveReady,receiveStarted,postCategory,postSample,batchId,batchPosition,batchSize,selectedAt,collectorSample,t,seconds); }
}
