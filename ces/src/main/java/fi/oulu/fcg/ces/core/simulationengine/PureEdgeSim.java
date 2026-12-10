/**
 *     PureEdgeSim:  A Simulation Framework for Performance Evaluation of Cloud, Edge and Mist Computing Environments 
 *
 *     This file is part of PureEdgeSim Project.
 *
 *     PureEdgeSim is free software: you can redistribute it and/or modify
 *     it under the terms of the GNU General Public License as published by
 *     the Free Software Foundation, either version 3 of the License, or
 *     (at your option) any later version.
 *
 *     PureEdgeSim is distributed in the hope that it will be useful,
 *     but WITHOUT ANY WARRANTY; without even the implied warranty of
 *     MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *     GNU General Public License for more details.
 *
 *     You should have received a copy of the GNU General Public License
 *     along with PureEdgeSim. If not, see <http://www.gnu.org/licenses/>.
 *     
 *     @author Charafeddine Mechalikh
 **/
package fi.oulu.fcg.ces.core.simulationengine;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;

/**
 * The {@code PureEdgeSim} class represents the discrete event simulation (DES)
 * engine. It manages all the events and the simulation entities.
 * <p>
 * An instance of this class is created by the
 * {@link fi.oulu.fcg.ces.core.simulationmanager.SimulationThread
 * SimulationThread} in the
 * {@link fi.oulu.fcg.ces.core.simulationmanager.SimulationThread#startSimulation()
 * startSimulation()} method. But it is not started until the
 * {@link fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager#startSimulation()
 * startSimulation()} method of the
 * {@link fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager
 * SimulationManager} is called.
 * <p>
 * Once the PureEdgeSim simulation engine has started, it notifies all
 * simulation entities of the start of the simulation in order to schedule their
 * first event. This is guaranteed by the {@link SimEntity#startInternal()
 * startInternal()} method.
 * 
 * @see fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim#start()
 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationThread#startSimulation()
 * @see SimEntity#startInternal()
 * @see fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager#startSimulation()
 * @see fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager#startInternal()
 *
 * @author Charafeddine Mechalikh
 * @since PureEdgeSim 5.0
 */
public class PureEdgeSim {
	private static final int CLOCK_TOLERANCE_ULPS = 4;
	List<SimEntity> entitiesList = new ArrayList<>();
	private final Map<Class<?>, Integer> entityCountsByAssignableClass = new HashMap<>();
	protected double time;
	protected boolean isRunning = true;
	protected FutureQueue<Event> events;
	protected long processedEvents;
	protected long scheduledEvents;
	protected long maximumEventQueueSize;
	protected long engineWallNanoseconds;
	protected long entityStartupNanoseconds;
	protected long entityShutdownNanoseconds;
	private final Map<EventProfileKey, MutableEventProfile> eventProfiles = new HashMap<>();

	/** Stable key used by the profiling artifact. */
	public record EventProfileKey(String entityClass, int eventTag) {
	}

	/** Immutable per-handler profiling result. */
	public record EventProfile(long processedCount, long handlerNanoseconds,
			long maximumHandlerNanoseconds) {
	}

	private static final class MutableEventProfile {
		private long processedCount;
		private long handlerNanoseconds;
		private long maximumHandlerNanoseconds;

		private void add(long elapsedNanoseconds) {
			processedCount++;
			handlerNanoseconds += elapsedNanoseconds;
			maximumHandlerNanoseconds = Math.max(maximumHandlerNanoseconds, elapsedNanoseconds);
		}

		private EventProfile snapshot() {
			return new EventProfile(processedCount, handlerNanoseconds, maximumHandlerNanoseconds);
		}
	}

	/**
	 * Gets the current simulation time in seconds.
	 * 
	 * @return the simulation time in seconds.
	 * 
	 * @see #clockInMinutes()
	 * @see #start()
	 */
	public double clock() {
		return time;
	}

	/**
	 * Creates an instance of the PureEdgeSim discrete event simulation engine.
	 * 
	 * @see PureEdgeSim
	 * @see #start()
	 */
	public PureEdgeSim() {
		events = new FutureQueue<>();
	}

	/**
	 * Starts the simulation. First, it notifies all simulation entities that the
	 * simulation has started by calling their {@link SimEntity#startInternal()
	 * startInternal()} method. The entities will then schedule their first events.
	 * Once, all the entities has scheduled their fist events, a loop will go
	 * through all those events to process them one by one, and the simulation time
	 * is updated according to the time of last processed event. With each processed
	 * events new events will added to the queue by the those entities. The
	 * simulation will stop either if the event queue is empty, or when the user
	 * terminates it by calling the {@link PureEdgeSim#terminate() terminate()}
	 * method.
	 * 
	 * @see fi.oulu.fcg.ces.core.simulationmanager.Simulation#launchSimulation()
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationThread#startSimulation()
	 * @see fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager#startSimulation()
	 * @see SimEntity#startInternal()
	 * @see #terminate()
	 */
	public void start() {
		long engineStart = System.nanoTime();
		// Notify all entities that the simulation has started.
		long phaseStart = System.nanoTime();
		entitiesList.forEach(SimEntity::startInternal);
		entityStartupNanoseconds = System.nanoTime() - phaseStart;

		while (runClockTickAndProcessFutureEvents(Double.MAX_VALUE) && isRunning) {
			// All the processing happens inside the method called above
		}

		// Iteration finished, notify all entities and clear their list
		phaseStart = System.nanoTime();
		entitiesList.forEach(SimEntity::onSimulationEnd);
		entityShutdownNanoseconds = System.nanoTime() - phaseStart;
		entitiesList.clear();
		entityCountsByAssignableClass.clear();
		engineWallNanoseconds = System.nanoTime() - engineStart;
	}
 
	/**
	 * Processes future events as long as the simulation end time has not reached.
	 * 
	 * @param until the time when simulation should be terminated.
	 * @return true if an event has been processed, false if the events queue empty,
	 *         in this case the simulation will be terminated.
	 * 
	 * @see #start()
	 * @see #processFutureEventsHappeningAtSameTimeOfTheFirstOne(Event)
	 */
	protected boolean runClockTickAndProcessFutureEvents(final double until) {

		if (getEventsQueue().isEmpty()) {
			return false;
		}

		final Event first = events.first();
		if (first.getTime() <= until) {
			processFutureEventsHappeningAtSameTimeOfTheFirstOne(first);
			return true;
		}

		return false;
	}

	/**
	 * Processes events happening at the same time as the first event in the queue,
	 * and updates the simulation time.
	 * 
	 * @param firstEvent the first event in the queue at this instant of the
	 *                   simulation.
	 * @see #start()
	 * @see #runClockTickAndProcessFutureEvents(double)
	 * @see #processEvent(Event)
	 */
	protected void processFutureEventsHappeningAtSameTimeOfTheFirstOne(final Event firstEvent) {
		processEvent(firstEvent);
		getEventsQueue().remove(firstEvent);

		// Stop at termination: events left at this instant must not change state
		// after the outputs have been written.
		while (isRunning && !getEventsQueue().isEmpty()) {
			final Event evt = getEventsQueue().first();
			if (evt.getTime() != firstEvent.getTime())
				break;
			processEvent(evt);
			events.remove(evt);
		}
	}

	/**
	 * Processes an event and updates the simulation time.
	 * 
	 * @param event the event to process.
	 * @see #start()
	 * @see #runClockTickAndProcessFutureEvents(double)
	 * @see #processFutureEventsHappeningAtSameTimeOfTheFirstOne(Event)
	 */
	protected void processEvent(final Event event) {
		if (event.getTime() < time) {
			final double magnitude = Math.max(Math.abs(event.getTime()), Math.abs(time));
			final double tolerance = CLOCK_TOLERANCE_ULPS * Math.ulp(magnitude);
			if (time - event.getTime() > tolerance) {
				final String msg = "Past event detected. Event time: %.17g Simulation clock: %.17g Delta: %.17g";
				throw new IllegalArgumentException(String.format(msg, event.getTime(), time, time - event.getTime()));
			}
		} else {
			time = event.getTime();
		}

		long handlerStart = System.nanoTime();
		event.getSimEntity().processEvent(event);
		long handlerNanoseconds = System.nanoTime() - handlerStart;
		processedEvents++;
		EventProfileKey key = new EventProfileKey(
				event.getSimEntity().getClass().getName(), event.getTag());
		eventProfiles.computeIfAbsent(key, ignored -> new MutableEventProfile())
				.add(handlerNanoseconds);

	}

	/**
	 * Adds an event to the queue
	 * 
	 * @param event the new event.
	 * @see SimEntity#schedule(SimEntity, Double, int)
	 * @see SimEntity#schedule(SimEntity, Double, int, Object)
	 * @see SimEntity#startInternal()
	 * @see FutureQueue
	 * @see #start()
	 * @see #runClockTickAndProcessFutureEvents(double)
	 * @see #processFutureEventsHappeningAtSameTimeOfTheFirstOne(Event)
	 */
	void insert(Event event) {
		events.add(event);
		recordScheduledEvent();
	}

	/**
	 * Adds an event to the head of the queue
	 * 
	 * @param event the new event.
	 * @see SimEntity#schedule(SimEntity, Double, int)
	 * @see SimEntity#schedule(SimEntity, Double, int, Object)
	 * @see SimEntity#startInternal()
	 * @see FutureQueue
	 * @see #start()
	 * @see #runClockTickAndProcessFutureEvents(double)
	 * @see #processFutureEventsHappeningAtSameTimeOfTheFirstOne(Event)
	 */
	public void insertFirst(Event event) {
		getEventsQueue().addFirst(event);
		recordScheduledEvent();
	}

	private void recordScheduledEvent() {
		scheduledEvents++;
		maximumEventQueueSize = Math.max(maximumEventQueueSize, events.size());
	}

	/**
	 * Adds a simulation entity to the entities list. The simulation entities are
	 * added to this list before starting the simulation. When the simulation is
	 * started it notifies all of them of the beginning of the simulation in order
	 * to schedule their first events.
	 * 
	 * @param simEntity the new simulation entity.
	 * 
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationThread#loadModels(DefaultSimulationManager
	 *      simulationManager)
	 * @see #start()
	 * @see SimEntity#startInternal()
	 */
	public void addEntity(SimEntity simEntity) {
		registerEntity(simEntity);
	}

	/**
	 * Registers an entity and returns the same class-scoped id produced by the
	 * former full-list scan. Counts are maintained for every SimEntity superclass
	 * so mixed base/subclass construction preserves {@code Class.isInstance}
	 * semantics in constant time.
	 */
	int registerEntity(SimEntity simEntity) {
		if (simEntity == null) {
			throw new IllegalArgumentException("Cannot register a null simulation entity");
		}
		Class<?> concreteClass = simEntity.getClass();
		int id = entityCountsByAssignableClass.getOrDefault(concreteClass, 0);
		entitiesList.add(simEntity);
		Class<?> type = concreteClass;
		while (type != null && SimEntity.class.isAssignableFrom(type)) {
			entityCountsByAssignableClass.merge(type, 1, Integer::sum);
			type = type.getSuperclass();
		}
		return id;
	}

	/**
	 * Terminates the simulation.
	 * 
	 * @see #start()
	 * @see PureEdgeSim
	 */
	public void terminate() {
		isRunning = false;
	}

	/**
	 * Gets the current simulation time in minutes.
	 * 
	 * @return simulation time in minutes.
	 * 
	 * @see #clock()
	 * @see #start()
	 */
	public int clockInMinutes() {
		return (int) (time / 60);
	}

	/**
	 * Gets the list of generated events.
	 * 
	 * @return events queue
	 */
	public FutureQueue<Event> getEventsQueue() {
		return events;
	}

	/**
	 * Gets the number of events whose handlers completed in this simulation.
	 *
	 * <p>The counter excludes events that remain queued at termination and an
	 * event whose handler throws. This makes event throughput reconcilable with
	 * successfully processed discrete-event work.</p>
	 *
	 * @return completed event-handler invocations
	 */
	public long getProcessedEventsCount() {
		return processedEvents;
	}

	public long getScheduledEventsCount() {
		return scheduledEvents;
	}

	public long getMaximumEventQueueSize() {
		return maximumEventQueueSize;
	}

	public long getEngineWallNanoseconds() {
		return engineWallNanoseconds;
	}

	public long getEntityStartupNanoseconds() {
		return entityStartupNanoseconds;
	}

	public long getEntityShutdownNanoseconds() {
		return entityShutdownNanoseconds;
	}

	public Map<EventProfileKey, EventProfile> getEventProfiles() {
		Map<EventProfileKey, EventProfile> snapshot = new HashMap<>();
		eventProfiles.forEach((key, value) -> snapshot.put(key, value.snapshot()));
		return Collections.unmodifiableMap(snapshot);
	}

}
