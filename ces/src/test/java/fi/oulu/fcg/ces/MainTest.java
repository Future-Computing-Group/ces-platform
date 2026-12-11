package fi.oulu.fcg.ces;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.util.Map;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;

import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;

public class MainTest {
	private boolean train;
	private boolean useLyapunov;

	@Before
	public void saveParameters() {
		train = CesSimulationParameters.train;
		useLyapunov = CesSimulationParameters.useLyapunov;
		CesSimulationParameters.useStackelberg = false;
		CesSimulationParameters.useLoadProportional = false;
		CesSimulationParameters.useFixedPrice = false;
	}

	@After
	public void restoreParameters() {
		CesSimulationParameters.train = train;
		CesSimulationParameters.useLyapunov = useLyapunov;
	}

	@Test
	public void lyapunovInTrainModePrintsLyapunovParametersNotDdpgOnes() {
		CesSimulationParameters.train = true;
		CesSimulationParameters.useLyapunov = true;

		String banner = Main.runBanner(Map.of());

		assertTrue(banner, banner.contains("Lyapunov pricing agent"));
		assertTrue(banner, banner.contains("lyapunovV: " + CesSimulationParameters.lyapunovV));
		assertTrue(banner, banner.contains("training mode"));
		assertFalse(banner, banner.contains("learningRateActor"));
	}

	@Test
	public void environmentOverridesAreEchoed() {
		String banner = Main.runBanner(Map.of("CES_RQ3C", "true", "CES_RQ3C_NATIVE_ORCHESTRATOR", "true"));

		assertTrue(banner, banner.contains("CES_RQ3C=true"));
		assertTrue(banner, banner.contains("CES_RQ3C_NATIVE_ORCHESTRATOR=true"));
		assertFalse(banner, banner.contains("CES_RQ3B="));
	}

	@Test
	public void bannerSaysWhenNetworkEnergyIsDisabled() {
		double wan = SimulationParameters.wanWattHourPerBit;
		try {
			SimulationParameters.wanWattHourPerBit = 0;
			assertTrue(Main.runBanner(Map.of()).contains("Network energy disabled"));
			SimulationParameters.wanWattHourPerBit = 1e-9;
			assertFalse(Main.runBanner(Map.of()).contains("Network energy disabled"));
		} finally {
			SimulationParameters.wanWattHourPerBit = wan;
		}
	}
}
