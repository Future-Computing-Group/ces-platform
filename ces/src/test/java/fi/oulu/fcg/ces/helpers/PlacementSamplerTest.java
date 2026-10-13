package fi.oulu.fcg.ces.helpers;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.Random;

import org.junit.Test;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import fi.oulu.fcg.ces.core.locationmanager.Location;

public class PlacementSamplerTest {

    @Test
    public void weightedZoneSamplingIsSeededAndInsideTheDeclaredCircle() {
        JsonObject placement = JsonParser.parseString("{" +
                "\"mode\":\"weighted_zones\",\"zones\":[{" +
                "\"id\":\"campus\",\"name\":\"Campus\"," +
                "\"x\":400,\"y\":300,\"radius\":100,\"weight\":1}]}" )
                .getAsJsonObject();
        Random firstRandom = new Random(42L);
        Random repeatedRandom = new Random(42L);

        for (int index = 0; index < 100; index++) {
            Location first = PlacementSampler.sample(placement, firstRandom, 1000, 800);
            Location repeated = PlacementSampler.sample(placement, repeatedRandom, 1000, 800);
            assertEquals(first.getXPos(), repeated.getXPos(), 0.0);
            assertEquals(first.getYPos(), repeated.getYPos(), 0.0);
            double distance = Math.hypot(first.getXPos() - 400.0, first.getYPos() - 300.0);
            assertTrue(distance <= 100.0);
        }
    }

    @Test
    public void uniformModePreservesLegacyWholeMapSampling() {
        JsonObject placement = JsonParser.parseString("{\"mode\":\"uniform\",\"zones\":[]}")
                .getAsJsonObject();

        Location location = PlacementSampler.sample(placement, new Random(9L), 1200, 900);

        assertTrue(location.getXPos() >= 0.0 && location.getXPos() < 1200.0);
        assertTrue(location.getYPos() >= 0.0 && location.getYPos() < 900.0);
    }
}
