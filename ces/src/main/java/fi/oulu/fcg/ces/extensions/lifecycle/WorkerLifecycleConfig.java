package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.JsonObject;
import java.util.Set;

/**
 * Validates the declared lifecycle and its timing profiles before the node
 * starts. Exact field sets keep legacy delays separate from their replacements.
 * Durations are in simulation seconds.
 */
public record WorkerLifecycleConfig(int workers, double dispatchSeconds, double workerStartDelaySeconds,
        double resultReadyDelaySeconds, double receiveSeconds, double verificationSeconds,
        WorkerControlDelay wakeupDelay, WorkerControlDelay admissionDelay, WorkerControlDelay handoffDelay, WorkerStateProfile stateProfile, WorkerDispatchProfile dispatchProfile, WorkerControlDelay postExecutionDelay, WorkerControlDelay notificationDelay, WorkerPostProfile postExecutionProfile, WorkerCollectorProfile collectorProfile, WorkerOverlapDispatchProfile overlapDispatchProfile, WorkerPostProfile notificationProfile, WorkerCollectorDurations durationProfile) {
    // V2 and later model collector wake and admission as separate events.
    boolean revised() { return wakeupDelay != null; }
    // Validate the field set for the selected model version. V6 uses the joint
    // overlap profile in place of the earlier serial dispatch profile.
    static WorkerLifecycleConfig parse(JsonObject value, int cores) {
        if (value == null || !value.has("mode") || !value.has("purpose")
                || !value.get("mode").isJsonPrimitive() || !value.get("mode").getAsJsonPrimitive().isString()
                || !value.get("purpose").isJsonPrimitive() || !value.get("purpose").getAsJsonPrimitive().isString()
                || !"ANALYTICAL".equals(value.get("purpose").getAsString()))
            throw new IllegalArgumentException("workerLifecycle requires an explicit analytical mode");
        String mode = value.get("mode").getAsString();
        boolean v6 = mode.equals("SERIAL_COLLECTOR_V6");
        boolean v5 = mode.equals("SERIAL_COLLECTOR_V5") || v6;
        boolean v4 = mode.equals("SERIAL_COLLECTOR_V4") || v5;
        boolean v3 = mode.equals("SERIAL_COLLECTOR_V3") || v4;
        boolean revised = mode.equals("SERIAL_COLLECTOR_V2") || v3;
        Set<String> fields = v5 ? Set.of("mode", "purpose", "workers", "dispatchProfile", "postExecutionDelay", "notificationDelay", "receiveSeconds", "verificationSeconds", "admissionDelay", "stateProfile") : v4 ? Set.of("mode", "purpose", "workers", "dispatchProfile", "resultReadyDelaySeconds", "receiveSeconds", "verificationSeconds", "admissionDelay", "stateProfile") : v3 ? Set.of("mode", "purpose", "workers", "dispatchSeconds", "resultReadyDelaySeconds", "receiveSeconds", "verificationSeconds", "admissionDelay", "stateProfile") : revised
                ? Set.of("mode", "purpose", "workers", "dispatchSeconds", "resultReadyDelaySeconds",
                        "receiveSeconds", "verificationSeconds", "collectorWakeupDelay", "admissionDelay", "workerStartDelay")
                : Set.of("mode", "purpose", "workers", "dispatchSeconds", "workerStartDelaySeconds",
                        "resultReadyDelaySeconds", "receiveSeconds", "verificationSeconds");
        if (v5 && value.has("postExecutionProfile")) {
            var extended = new java.util.HashSet<>(fields);
            extended.remove("postExecutionDelay"); extended.add("postExecutionProfile"); extended.add("collectorProfile");
            fields = Set.copyOf(extended);
        }
        // V6 uses joint dispatch offsets and explicit post and collector profiles.
        if(v6) {
            if(!value.has("postExecutionProfile")) throw new IllegalArgumentException("V6 requires calibrated return profiles");
            var extended=new java.util.HashSet<>(fields); extended.remove("dispatchProfile");extended.add("overlapDispatchProfile");fields=Set.copyOf(extended);
        }
        if (v6 && value.has("notificationProfile")) {
            var extended=new java.util.HashSet<>(fields); extended.add("notificationProfile"); fields=Set.copyOf(extended);
        }
        // Empirical receive and verification samples replace the scalar durations.
        // Zero placeholders keep one source for each service cost.
        if(v5 && value.has("collectorDurationProfile")) {
            if(!value.has("postExecutionProfile") || seconds(value,"receiveSeconds")!=0 || seconds(value,"verificationSeconds")!=0)
                throw new IllegalArgumentException("Empirical collector durations require zero fixed placeholders and calibrated returns");
            var extended=new java.util.HashSet<>(fields);extended.add("collectorDurationProfile");fields=Set.copyOf(extended);
        }
        if ((!revised && !mode.equals("SERIAL_COLLECTOR_V1")) || !value.keySet().equals(fields))
            throw new IllegalArgumentException("workerLifecycle fields must exactly match its declared mode");
        int workers;
        try {
            if (!value.get("workers").isJsonPrimitive() || !value.get("workers").getAsJsonPrimitive().isNumber())
                throw new IllegalArgumentException("workerLifecycle workers must be an integer");
            workers = value.get("workers").getAsBigDecimal().intValueExact();
        } catch (ArithmeticException ex) {
            throw new IllegalArgumentException("workerLifecycle workers must be an integer", ex);
        }
        if (workers < 1 || workers > cores || workers > 4096)
            throw new IllegalArgumentException("workerLifecycle workers must fit configured cores");
        return new WorkerLifecycleConfig(workers, v4 ? 0 : seconds(value, "dispatchSeconds"),
                revised ? 0 : seconds(value, "workerStartDelaySeconds"), v5 ? 0 : seconds(value, "resultReadyDelaySeconds"),
                seconds(value, "receiveSeconds"), seconds(value, "verificationSeconds"),
                v3 ? zero() : revised ? WorkerControlDelay.parse(value.get("collectorWakeupDelay")) : null,
                revised ? WorkerControlDelay.parse(value.get("admissionDelay")) : null,
                v3 ? zero() : revised ? WorkerControlDelay.parse(value.get("workerStartDelay")) : null,
                v3 ? WorkerStateProfile.parse(value.getAsJsonObject("stateProfile"), workers, v6) : null,
                v4 && !v6 ? WorkerDispatchProfile.parse(value.getAsJsonObject("dispatchProfile"), workers) : null,
                v5 && !value.has("postExecutionProfile") ? WorkerControlDelay.parse(value.get("postExecutionDelay")) : null,
                v5 ? WorkerControlDelay.parse(value.get("notificationDelay")) : null,
                v5 && value.has("postExecutionProfile") ? WorkerPostProfile.parse(value.getAsJsonObject("postExecutionProfile")) : null,
                v5 && value.has("postExecutionProfile") ? WorkerCollectorProfile.parse(value.getAsJsonObject("collectorProfile")) : null,
                v6 ? WorkerOverlapDispatchProfile.parse(value.getAsJsonObject("overlapDispatchProfile"),workers) : null,
                v6 && value.has("notificationProfile") ? WorkerPostProfile.parse(value.getAsJsonObject("notificationProfile")) : null,
                v5 && value.has("collectorDurationProfile") ? WorkerCollectorDurations.parse(value.getAsJsonObject("collectorDurationProfile")) : null);
    }

    // Structured modes draw wake and legacy handoff from the state profile.
    // The zero marker keeps the revised-control path enabled.
    private static WorkerControlDelay zero() {
        JsonObject o = new JsonObject(); o.addProperty("mode", "FIXED"); o.addProperty("seconds", 0); return WorkerControlDelay.parse(o);
    }

    private static double seconds(JsonObject value, String key) {
        var element = value.get(key);
        if (!element.isJsonPrimitive() || !element.getAsJsonPrimitive().isNumber())
            throw new IllegalArgumentException(key + " must be numeric");
        double result = element.getAsDouble();
        if (!Double.isFinite(result) || result < 0 || result > 86400)
            throw new IllegalArgumentException(key + " must be finite and in 0..86400 seconds");
        return result;
    }
}
