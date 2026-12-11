package fi.oulu.fcg.ces.core.network;

import fi.oulu.fcg.ces.extensions.network.NetworkTraceProfile;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.fail;

import org.junit.Test;

public class NetworkTraceProfileTest {
    @Test
    public void holdLastPreservesPairedTemporalSamples() {
        NetworkTraceProfile profile = new NetworkTraceProfile(
                10.0,
                NetworkTraceProfile.ReplayMode.HOLD_LAST,
                1,
                new double[] {0.001, 0.002, 0.004},
                new double[] {1e6, 2e6, 4e6});

        assertEquals(0.002, profile.latencyAt(0.0), 1e-12);
        assertEquals(2e6, profile.bandwidthAt(9.999), 1e-6);
        assertEquals(0.004, profile.latencyAt(10.0), 1e-12);
        assertEquals(4e6, profile.bandwidthAt(1000.0), 1e-6);
    }

    @Test
    public void loopUsesTheSameOffsetAndIntervalOnEveryReplay() {
        NetworkTraceProfile profile = new NetworkTraceProfile(
                5.0,
                NetworkTraceProfile.ReplayMode.LOOP,
                2,
                new double[] {0.001, 0.002, 0.003},
                new double[] {1e6, 2e6, 3e6});

        assertEquals(2, profile.indexAt(0.0));
        assertEquals(0, profile.indexAt(5.0));
        assertEquals(1, profile.indexAt(10.0));
        assertEquals(2, profile.indexAt(15.0));
    }

    @Test
    public void capacityIsIntegratedAcrossSampleBoundaries() {
        NetworkTraceProfile profile = new NetworkTraceProfile(
                1.0, NetworkTraceProfile.ReplayMode.HOLD_LAST, 0,
                new double[] {0.0, 0.0}, new double[] {10.0, 100.0});
        assertEquals(10.0, profile.bitsBetween(0.0, 1.0), 1e-12);
        assertEquals(55.0, profile.bitsBetween(0.5, 1.5), 1e-12);
        assertEquals(1000.0, profile.bitsBetween(5.0, 15.0), 1e-9);
        assertEquals(1.05, profile.secondsToServe(0.0, 15.0), 1e-12);
        assertEquals(10.0, profile.secondsToServe(5.0, 1000.0), 1e-9);

        NetworkTraceProfile loop = new NetworkTraceProfile(
                1.0, NetworkTraceProfile.ReplayMode.LOOP, 1,
                new double[] {0.0, 0.0}, new double[] {10.0, 100.0});
        assertEquals(220.0, loop.bitsBetween(0.0, 4.0), 1e-12);
        assertEquals(2.05, loop.secondsToServe(0.0, 115.0), 1e-12);
    }

    @Test
    public void rejectsUnpairedOrNonPhysicalSamples() {
        expectIllegalArgument(() -> new NetworkTraceProfile(
                    10.0, NetworkTraceProfile.ReplayMode.LOOP, 0,
                    new double[] {0.001, 0.002}, new double[] {1e6}));
        expectIllegalArgument(() -> new NetworkTraceProfile(
                    10.0, NetworkTraceProfile.ReplayMode.LOOP, 0,
                    new double[] {0.001, -0.002}, new double[] {1e6, 2e6}));
    }

    @Test
    public void rejectsNonFiniteOrNegativeServiceInputs() {
        NetworkTraceProfile loop = new NetworkTraceProfile(
                1.0, NetworkTraceProfile.ReplayMode.LOOP, 0,
                new double[] {0.0, 0.0}, new double[] {10.0, 100.0});
        expectIllegalArgument(() -> loop.secondsToServe(Double.NaN, 10.0));
        expectIllegalArgument(() -> loop.secondsToServe(0.0, Double.POSITIVE_INFINITY));
        expectIllegalArgument(() -> loop.secondsToServe(0.0, -1.0));
        expectIllegalArgument(() -> loop.bitsBetween(Double.NaN, 1.0));
        assertEquals(0.0, loop.secondsToServe(0.0, 0.0), 0.0);
        assertEquals(0.0, loop.bitsBetween(2.0, 1.0), 0.0);
    }

    private void expectIllegalArgument(Runnable action) {
        try {
            action.run();
            fail("expected IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
            // Expected.
        }
    }
}
