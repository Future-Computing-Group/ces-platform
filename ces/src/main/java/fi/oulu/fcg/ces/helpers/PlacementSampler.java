package fi.oulu.fcg.ces.helpers;

import java.util.Random;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import fi.oulu.fcg.ces.core.locationmanager.Location;

/** Deterministic initial-device placement for the canonical CES contract. */
public final class PlacementSampler {

    private PlacementSampler() {
    }

    public static Location sample(JsonObject devicePlacement, Random random,
            int mapWidth, int mapLength) {
        if (devicePlacement == null
                || "uniform".equals(devicePlacement.has("mode")
                        ? devicePlacement.get("mode").getAsString() : "uniform")) {
            return new Location(random.nextInt(mapWidth), random.nextInt(mapLength));
        }

        JsonArray zones = devicePlacement.getAsJsonArray("zones");
        double totalWeight = 0.0;
        for (int index = 0; index < zones.size(); index++) {
            totalWeight += zones.get(index).getAsJsonObject().get("weight").getAsDouble();
        }
        double draw = random.nextDouble() * totalWeight;
        JsonObject selected = zones.get(zones.size() - 1).getAsJsonObject();
        double cumulative = 0.0;
        for (int index = 0; index < zones.size(); index++) {
            JsonObject candidate = zones.get(index).getAsJsonObject();
            cumulative += candidate.get("weight").getAsDouble();
            if (draw <= cumulative) {
                selected = candidate;
                break;
            }
        }

        // sqrt(U) is required for uniform area density inside a circle.
        double radius = selected.get("radius").getAsDouble() * Math.sqrt(random.nextDouble());
        double angle = 2.0 * Math.PI * random.nextDouble();
        double x = selected.get("x").getAsDouble() + radius * Math.cos(angle);
        double y = selected.get("y").getAsDouble() + radius * Math.sin(angle);
        return new Location(
                Math.min(mapWidth, Math.max(0.0, x)),
                Math.min(mapLength, Math.max(0.0, y)));
    }
}
