package fi.oulu.fcg.ces.core.network;

import fi.oulu.fcg.ces.extensions.network.NetworkTransportOverheadProfile;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class NetworkTransportOverheadProfileTest {
    @Test
    public void noneAddsNoOverhead() {
        assertFalse(NetworkTransportOverheadProfile.NONE.isEnabled());
        assertEquals(0.0, NetworkTransportOverheadProfile.NONE.sampleForTask(7), 0.0);
    }

    @Test
    public void empiricalSamplingIsDeterministicByTask() {
        NetworkTransportOverheadProfile profile =
                new NetworkTransportOverheadProfile(new double[] {0.01, 0.02, 0.03}, 42L);
        assertTrue(profile.isEnabled());
        assertEquals(3, profile.sampleCount());
        assertEquals(profile.sampleForTask(99), profile.sampleForTask(99), 0.0);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNegativeOverhead() {
        new NetworkTransportOverheadProfile(new double[] {-0.01}, 1L);
    }
}
