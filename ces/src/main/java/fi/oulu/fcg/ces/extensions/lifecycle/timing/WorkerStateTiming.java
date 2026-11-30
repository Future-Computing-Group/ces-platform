package fi.oulu.fcg.ces.extensions.lifecycle.timing;

/**
 * Causal histories and sampled execution effects for the structured worker
 * model. Collector wait age belongs to the triggering arrival. Worker idle age
 * runs from previous verified release to current admission. The execution
 * draw records the vector and residual used.
 */
public record WorkerStateTiming(String episode, String calibrationHash, int vector,
        double runEffect, double workerEffect, double residual, boolean firstDispatch,
        double workerIdle, double collectorAge, int occupied, String wakeCategory, String handoffCategory) {
    public static WorkerStateTiming empty(String episode,String hash) {
        return new WorkerStateTiming(episode,hash,-1,Double.NaN,Double.NaN,Double.NaN,false,
                Double.NaN,Double.NaN,-1,"NONE","NONE");
    }
    public WorkerStateTiming wake(double age,int count,String category) {
        return new WorkerStateTiming(episode,calibrationHash,vector,runEffect,workerEffect,residual,firstDispatch,workerIdle,age,count,category,handoffCategory);
    }
    // Later dispatch and post-processing reuse this snapshot of the worker history.
    public WorkerStateTiming admission(boolean first,double idle) {
        return new WorkerStateTiming(episode,calibrationHash,vector,runEffect,workerEffect,residual,first,idle,collectorAge,occupied,wakeCategory,handoffCategory);
    }
    public WorkerStateTiming handoff(String category) {
        return new WorkerStateTiming(episode,calibrationHash,vector,runEffect,workerEffect,residual,firstDispatch,workerIdle,collectorAge,occupied,wakeCategory,category);
    }
    public WorkerStateTiming execution(int selected,double a,double b,double e) {
        return new WorkerStateTiming(episode,calibrationHash,selected,a,b,e,firstDispatch,workerIdle,collectorAge,occupied,wakeCategory,handoffCategory);
    }
}
