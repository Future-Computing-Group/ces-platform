package fi.oulu.fcg.ces.core.taskgenerator;

/** One immutable task from a validated {@code ces-task-trace/v1} artifact. */
public record TaskTraceEntry(
        int taskId,
        int applicationId,
        String application,
        String workload,
        int scale,
        int originDeviceIndex,
        double arrivalSeconds,
        double workUnits,
        long requestBytes,
        long resultBytes,
        long containerBytes,
        double deadlineSeconds,
        String expectedChecksum, double workingRamMiB) {

    public TaskTraceEntry(int taskId, int applicationId, String application, String workload,
            int scale, int originDeviceIndex, double arrivalSeconds, double workUnits,
            long requestBytes, long resultBytes, long containerBytes, double deadlineSeconds,
            String expectedChecksum) {
        this(taskId, applicationId, application, workload, scale, originDeviceIndex,
             arrivalSeconds, workUnits, requestBytes, resultBytes, containerBytes,
             deadlineSeconds, expectedChecksum, -1);
    }
    public TaskTraceEntry {
        if ((!Double.isFinite(workingRamMiB) || (workingRamMiB < 0 && workingRamMiB != -1)) || taskId < 1 || applicationId < 0 || application == null || application.isBlank()
                || workload == null || workload.isBlank() || scale < 1 || originDeviceIndex < 0
                || !Double.isFinite(arrivalSeconds) || arrivalSeconds < 0.0
                || !Double.isFinite(workUnits) || workUnits <= 0.0
                || requestBytes < 1 || resultBytes < 0 || containerBytes < 0
                || requestBytes > Long.MAX_VALUE / 8 || resultBytes > Long.MAX_VALUE / 8
                || containerBytes > Long.MAX_VALUE / 8
                || !Double.isFinite(deadlineSeconds) || deadlineSeconds <= 0.0
                || expectedChecksum == null
                || !expectedChecksum.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("Invalid task trace entry " + taskId);
        }
    }
}
