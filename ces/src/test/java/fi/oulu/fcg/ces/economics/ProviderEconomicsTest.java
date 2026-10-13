package fi.oulu.fcg.ces.economics;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class ProviderEconomicsTest {

    @Test
    public void normalizedActionMapsToCurrencyContract() {
        ProviderEconomics economics = ProviderEconomics.defaults();

        assertEquals(economics.maxTariffPerGi() * 0.25, economics.tariffPerGi(0.25), 1e-15);
        assertEquals(economics.maxTariffPerGi() * 0.25 * 2.0,
                economics.contractedCharge(0.25, 2_000.0), 1e-15);
    }

    @Test
    public void facilityEnergyIncludesPueAndCurrencyConversion() {
        ProviderEconomics economics = new ProviderEconomics(
                "USD", 0.20, 1.20, 1e-5, 0.5, 0.0, 0.01, 0.10, 0.02, 1.0);

        double energyKWh = economics.facilityEnergyKWh(1_000.0, 3_600.0);
        assertEquals(1.2, energyKWh, 1e-12);
        assertEquals(0.24, economics.energyCost(energyKWh), 1e-12);
    }

    @Test
    public void networkInfrastructureAndSlaCostsAreExplicit() {
        ProviderEconomics economics = new ProviderEconomics(
                "USD", 0.20, 1.0, 1e-5, 0.5, 0.02, 0.08, 0.25, 0.10, 2.0);

        assertEquals(0.10, economics.networkCost(8_000_000_000.0, 8_000_000_000.0), 1e-12);
        assertEquals(0.50, economics.infrastructureCost(false, 5, 3_600.0), 1e-12);
        assertEquals(2.0, economics.infrastructureCost(true, 1, 3_600.0), 1e-12);
        assertEquals(0.75, economics.slaPenalty(3.0), 1e-12);
    }

    @Test(expected = IllegalArgumentException.class)
    public void pueBelowOneIsRejected() {
        new ProviderEconomics("USD", 0.2, 0.9, 1e-5, 0.5, 0, 0, 0, 0, 0);
    }
}
