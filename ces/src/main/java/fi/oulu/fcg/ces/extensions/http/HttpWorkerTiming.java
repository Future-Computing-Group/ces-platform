package fi.oulu.fcg.ces.extensions.http;

/** Local write return and receiver completion are deliberately different clocks. */
public record HttpWorkerTiming(String calibrationSha256, String state, int workerSlot,
        int sampleIndex, double arrival, double responseReserved, double admitted,
        double executionStart, double executionFinish, double parentReceived, double workerReleased,
        double sendStarted, double writeReturned) {}
