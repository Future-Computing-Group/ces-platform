package fi.oulu.fcg.ces.core.network;

import fi.oulu.fcg.ces.extensions.network.TcpSlowStartModel;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class TcpSlowStartModelTest {
    @Test
    public void oneInitialWindowNeedsNoAdditionalRound() {
        assertEquals(0.0, TcpSlowStartModel.additionalDelaySeconds(
                14_600 * 8.0, 100_000_000, 0.01, 14_600), 0.0);
    }

    @Test
    public void thirtyTwoKibNeedsOneAckRound() {
        double delay = TcpSlowStartModel.additionalDelaySeconds(
                32_768 * 8.0, 100_000_000, 0.01, 14_600);
        assertEquals(0.02 - 14_600 * 8.0 / 100_000_000, delay, 1e-12);
    }

    @Test
    public void serializationCanHideTheAckRound() {
        assertEquals(0.0, TcpSlowStartModel.additionalDelaySeconds(
                32_768 * 8.0, 1_000_000, 0.01, 14_600), 0.0);
    }

    @Test
    public void largerTransferNeedsMoreRounds() {
        assertTrue(TcpSlowStartModel.additionalDelaySeconds(
                1_048_576 * 8.0, 100_000_000, 0.01, 14_600) > 0.06);
    }
}
