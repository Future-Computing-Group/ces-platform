package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.*;
import java.util.*;

/**
 * Serial dispatch law introduced in V4 and used by V5. It separates batch
 * bookkeeping from send duration. Handoff follows send return.
 */
final class WorkerDispatchProfile {
    record Draw(double seconds, String category) {
    }

    private record Bin(double lower, double upper, WorkerControlDelay delay) {
    }

    private final Map<Integer, WorkerControlDelay> batches = new HashMap<>();
    private final List<Bin> later = new ArrayList<>();
    private final WorkerControlDelay first, between;

    private WorkerDispatchProfile(JsonObject value, int workers) {
        if (value == null || !value.keySet().equals(Set.of("batchSetup", "betweenSends", "firstSend", "laterSend")))
            throw new IllegalArgumentException("V4 dispatch fields must match exactly");
        if (!value.get("batchSetup").isJsonObject())
            throw new IllegalArgumentException("Batch setup object required");
        JsonObject setup = value.getAsJsonObject("batchSetup");
        if (setup.size() != workers)
            throw new IllegalArgumentException("Every batch size needs calibration");
        for (int size = 1; size <= workers; size++)
            batches.put(size, WorkerControlDelay.parse(setup.get(Integer.toString(size))));
        first = WorkerControlDelay.parse(value.get("firstSend"));
        between = WorkerControlDelay.parse(value.get("betweenSends"));
        if (!value.get("laterSend").isJsonArray() || value.getAsJsonArray("laterSend").isEmpty()
                || value.getAsJsonArray("laterSend").size() > 100000)
            throw new IllegalArgumentException("Later-send bins required");
        double lower = 0;
        for (JsonElement item : value.getAsJsonArray("laterSend")) {
            if (!item.isJsonObject()
                    || !item.getAsJsonObject().keySet().equals(Set.of("lowerSeconds", "upperSeconds", "delay")))
                throw new IllegalArgumentException("Invalid send bin");
            JsonObject bin = item.getAsJsonObject();
            double a = number(bin.get("lowerSeconds")), b = number(bin.get("upperSeconds"));
            if (a != lower || b <= a || b > 86400)
                throw new IllegalArgumentException("Discontinuous send support");
            later.add(new Bin(a, b, WorkerControlDelay.parse(bin.get("delay"))));
            lower = b;
        }
    }

    static WorkerDispatchProfile parse(JsonObject value, int workers) {
        return new WorkerDispatchProfile(value, workers);
    }

    private static double number(JsonElement e) {
        if (e == null || !e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber()
                || !Double.isFinite(e.getAsDouble()))
            throw new IllegalArgumentException("Finite numeric send boundary required");
        return e.getAsDouble();
    }

    // The first send pays batch-size setup. Subsequent sends pay the inter-send cost.
    double bookkeeping(int size, int position, String node, int task) {
        if (!batches.containsKey(size) || position < 0 || position >= size)
            throw new IllegalArgumentException("Invalid dispatch batch");
        return position == 0 ? batches.get(size).sample("V4-batch-" + size, node, task)
                : between.sample("V4-between", node, task);
    }

    // First send has no previous return. Later sends select a bin by elapsed time since return.
    Draw send(boolean initial, double age, String node, int task) {
        if (initial)
            return new Draw(first.sample("V4-first-send", node, task), "first");
        if (!Double.isFinite(age) || age < 0)
            throw new IllegalArgumentException("Invalid recent send activity");
        for (int i = 0; i < later.size(); i++) {
            Bin bin = later.get(i);
            if (age >= bin.lower() && (age < bin.upper() || i == later.size() - 1 && age == bin.upper()))
                return new Draw(bin.delay().sample("V4-send-" + i, node, task), "age-" + i);
        }
        throw new IllegalArgumentException("V4 unsupported recent send activity: " + age);
    }
}
