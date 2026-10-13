package fi.oulu.fcg.ces.core.energy;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.fail;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;

import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;

public class EnergyModelComputingNodeTest {

    private double previousTransmissionCoefficient;
    private double previousReceptionCoefficient;

    @Before
    public void rememberCoefficients() {
        previousTransmissionCoefficient = SimulationParameters.wifiDeviceTransmissionWattHourPerBit;
        previousReceptionCoefficient = SimulationParameters.wifiDeviceReceptionWattHourPerBit;
        SimulationParameters.wifiDeviceTransmissionWattHourPerBit = 2.0;
        SimulationParameters.wifiDeviceReceptionWattHourPerBit = 0.5;
    }

    @After
    public void restoreCoefficients() {
        SimulationParameters.wifiDeviceTransmissionWattHourPerBit = previousTransmissionCoefficient;
        SimulationParameters.wifiDeviceReceptionWattHourPerBit = previousReceptionCoefficient;
    }

    @Test
    public void elapsedIntegrationIsIndependentOfPeriodicPartitionAndIncludesPartialIntervals() {
        EnergyModelComputingNode whole = new EnergyModelComputingNode(200, 50);
        EnergyModelComputingNode split = new EnergyModelComputingNode(200, 50);
        whole.integrateComputeEnergy(2.5, .5);
        split.integrateComputeEnergy(1, .5);
        split.integrateComputeEnergy(1, .5);
        split.integrateComputeEnergy(.5, .5);
        assertEquals(312.5 / 3600, whole.getCpuEnergyConsumption(), 1e-12);
        assertEquals(whole.getCpuEnergyConsumption(), split.getCpuEnergyConsumption(), 1e-12);
        whole.integrateComputeEnergy(0, 1);
        assertEquals(312.5 / 3600, whole.getCpuEnergyConsumption(), 1e-12);
        assertIllegalArgument(() -> whole.integrateComputeEnergy(-1, 0));
        assertIllegalArgument(() -> whole.integrateComputeEnergy(1, 1.1));
        assertIllegalArgument(() -> whole.integrateComputeEnergy(Double.NaN, 0));
    }

    @Test
    public void transmissionAndReceptionUseTheirOwnAsymmetricCoefficients() {
        EnergyModelComputingNode energy = new EnergyModelComputingNode(0, 0);
        energy.setConnectivityType("wifi");

        energy.updatewirelessEnergyConsumption(10, EnergyModelComputingNode.TRANSMISSION);
        assertEquals(20.0, energy.getTotalEnergyConsumption(), 1e-12);

        energy.updatewirelessEnergyConsumption(10, EnergyModelComputingNode.RECEPTION);
        assertEquals(25.0, energy.getTotalEnergyConsumption(), 1e-12);
    }

    @Test
    public void invalidDirectionAndWorkloadFailFast() {
        EnergyModelComputingNode energy = new EnergyModelComputingNode(0, 0);
        energy.setConnectivityType("wifi");

        assertIllegalArgument(() -> energy.updatewirelessEnergyConsumption(1, 99));
        assertIllegalArgument(
                () -> energy.updatewirelessEnergyConsumption(-1, EnergyModelComputingNode.TRANSMISSION));
        assertIllegalArgument(
                () -> energy.updatewirelessEnergyConsumption(Double.NaN, EnergyModelComputingNode.RECEPTION));
    }

    private static void assertIllegalArgument(Runnable operation) {
        try {
            operation.run();
            fail("Expected IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
            // Expected fail-fast validation path.
        }
    }
}
