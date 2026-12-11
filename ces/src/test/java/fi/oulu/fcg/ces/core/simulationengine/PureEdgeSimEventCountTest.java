package fi.oulu.fcg.ces.core.simulationengine;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class PureEdgeSimEventCountTest {

	@Test
	public void countsEveryCompletedHandlerIncludingSameTimeEvents() {
		PureEdgeSim simulation = new PureEdgeSim();
		new CountingEntity(simulation, false);

		simulation.start();

		assertEquals(3, simulation.getProcessedEventsCount());
		assertEquals(3, simulation.getScheduledEventsCount());
		assertEquals(3, simulation.getMaximumEventQueueSize());
		assertEquals(3, simulation.getEventProfiles().values().stream()
				.mapToLong(PureEdgeSim.EventProfile::processedCount).sum());
		assertTrue(simulation.getEngineWallNanoseconds() > 0);
	}

	@Test
	public void excludesHandlerThatThrows() {
		PureEdgeSim simulation = new PureEdgeSim();
		new CountingEntity(simulation, true);

		try {
			simulation.start();
		} catch (IllegalStateException expected) {
			// The failed handler must not be reported as processed work.
		}

		assertEquals(0, simulation.getProcessedEventsCount());
		assertEquals(1, simulation.getScheduledEventsCount());
		assertTrue(simulation.getEventProfiles().isEmpty());
	}

	@Test
	public void clampsOneUlpRoundoffWithoutMovingClockBackward() {
		PureEdgeSim simulation = new PureEdgeSim();
		new RoundoffEntity(simulation, Math.nextDown(1.0));

		simulation.start();

		assertEquals(1.0, simulation.clock(), 0.0);
		assertEquals(2, simulation.getProcessedEventsCount());
	}

	@Test
	public void rejectsMateriallyPastEvents() {
		PureEdgeSim simulation = new PureEdgeSim();
		new RoundoffEntity(simulation, 0.999);

		IllegalArgumentException error = null;
		try {
			simulation.start();
		} catch (IllegalArgumentException expected) {
			error = expected;
		}

		org.junit.Assert.assertNotNull(error);
		org.junit.Assert.assertTrue(error.getMessage().contains("Delta:"));
		assertEquals(1, simulation.getProcessedEventsCount());
	}

	@Test
	public void stopsSameTimeEventsAfterTermination() {
		PureEdgeSim simulation = new PureEdgeSim();
		new TerminatingEntity(simulation);

		simulation.start();

		// The terminating event (tag 1) runs; the event at the same instant after it does not.
		assertEquals(1, simulation.getProcessedEventsCount());
	}

	private static final class TerminatingEntity extends SimEntity {
		private TerminatingEntity(PureEdgeSim simulation) {
			super(simulation);
		}

		@Override
		protected void startInternal() {
			schedule(this, 1.0, 1);
			schedule(this, 1.0, 2);
		}

		@Override
		protected void onSimulationEnd() {
			// No cleanup needed for this unit test entity.
		}

		@Override
		protected void processEvent(Event event) {
			if (event.getTag() == 1) {
				getSimulation().terminate();
			}
		}
	}

	private static final class CountingEntity extends SimEntity {
		private final boolean failFirst;

		private CountingEntity(PureEdgeSim simulation, boolean failFirst) {
			super(simulation);
			this.failFirst = failFirst;
		}

		@Override
		protected void startInternal() {
			scheduleNow(this, 1);
			if (!failFirst) {
				scheduleNow(this, 2);
				schedule(this, 1, 3);
			}
		}

		@Override
		protected void onSimulationEnd() {
			// No cleanup needed for this unit test entity.
		}

		@Override
		protected void processEvent(Event event) {
			if (failFirst) {
				throw new IllegalStateException("controlled handler failure");
			}
		}
	}

	private static final class RoundoffEntity extends SimEntity {
		private final double secondEventTime;
		private boolean inserted;

		private RoundoffEntity(PureEdgeSim simulation, double secondEventTime) {
			super(simulation);
			this.secondEventTime = secondEventTime;
		}

		@Override
		protected void startInternal() {
			schedule(this, 1.0, 1);
		}

		@Override
		protected void onSimulationEnd() {
			// No cleanup needed for this unit test entity.
		}

		@Override
		protected void processEvent(Event event) {
			if (!inserted) {
				inserted = true;
				getSimulation().insert(new Event(this, secondEventTime, 2));
			}
		}
	}
}
