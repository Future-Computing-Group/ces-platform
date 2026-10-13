package fi.oulu.fcg.ces.helpers;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class OperationalCarbonAccountingTest {

    @Test
    public void convertsWhPueAndIntensityWithoutUnitDrift() {
        assertEquals(600.0, OperationalCarbonAccounting.emissionsGco2(
                1_000.0, 1.5, 400.0), 1e-12);
    }

    @Test
    public void convertsRunTotalToHourlyRate() {
        assertEquals(200.0, OperationalCarbonAccounting.rateGco2PerHour(
                50.0, 900.0), 1e-12);
    }

    @Test
    public void meteredHorizonIncludesPostGenerationTaskDrain() {
        assertEquals(17.0,
                OperationalCarbonAccounting.meteredHorizonSeconds(12.0, 17.0),
                0.0);
        assertEquals(12.0,
                OperationalCarbonAccounting.meteredHorizonSeconds(12.0, 11.5),
                0.0);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNegativeEnergy() {
        OperationalCarbonAccounting.emissionsGco2(-1.0, 1.0, 100.0);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsPueBelowOne() {
        OperationalCarbonAccounting.emissionsGco2(1.0, 0.9, 100.0);
    }
}
