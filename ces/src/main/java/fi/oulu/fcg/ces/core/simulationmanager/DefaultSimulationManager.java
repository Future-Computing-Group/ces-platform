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
package fi.oulu.fcg.ces.core.simulationmanager;

import java.io.IOException;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.network.NetworkModel;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.TYPES;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationvisualizer.SimulationVisualizer;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

/**
 * The {@code SimulationManager} class represents the default implementation of
 * the simulation manager. It schedules the offloading of tasks, links the
 * different modules and manages the simulation.
 * <p>
 * When the {@link SimulationThread#startSimulation()} method is called, it
 * creates an instance of the SimulationManager, and launches the different
 * modules. Afterwards, it tells the SimulationManager to start the simulation,
 * by calling its {@link #startSimulation()} method. Once called, the simulation
 * engine will start, announcing the beginning of the simulation.
 * 
 * @see #startSimulation()
 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationThread#startSimulation()
 * @see fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim#start()
 *
 * @author Charafeddine Mechalikh
 * @since PureEdgeSim 4.2
 */
public class DefaultSimulationManager extends SimulationManager {

	/**
	 * Simulation progress parameters.
	 **/
	protected int lastWrittenNumber = 0;
	protected int oldProgress = -1;

	/**
	 * The number of failed tasks.
	 **/
	protected int failedTasksCount = 0;

	/**
	 * The total number of executed tasks.
	 **/
	protected int tasksCount = 0;

	/**
	 * Used to show the tasks success rate in the live chart
	 **/
	protected int sentTasks = 0;

	/**
	 * Initializes the simulation manager.
	 * 
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationThread#startSimulation()
	 * 
	 * @param simLog       The simulation logger
	 * @param pureEdgeSim  The CloudSim simulation engine.
	 * @param simulationId The simulation ID
	 * @param iteration    Which simulation run
	 * @param scenario     The scenario is composed of the algorithm and
	 *                     architecture that are being used, and the number of edge
	 *                     devices.
	 */
	public DefaultSimulationManager(SimLog simLog, PureEdgeSim pureEdgeSim, int simulationId, int iteration,
			Scenario scenario) {
		super(simLog, pureEdgeSim, simulationId, iteration, scenario);
	}

	/**
	 * Starts PureEdgeSim simulation engine
	 * 
	 * @see fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim#start()
	 */
	@Override
	public void startSimulation() {
		// Show real-time results during the simulation.
		if (SimulationParameters.displayRealTimeCharts && !SimulationParameters.parallelism_enabled)
			simulationVisualizer = new SimulationVisualizer(this);

		simLog.print("%s -  %s", getClass().getSimpleName(), scenario.toString());
		simulation.start();
	}

	/**
	 * Defines the logic to be performed by the simulation manager when the
	 * simulation starts.
	 */
	@Override
	public void startInternal() {
		// Initialize logger variables.
		simLog.setGeneratedTasks(taskList.size());
		simLog.setCurrentOrchPolicy(scenario.getStringOrchArchitecture());

		simLog.print("%s - Simulation: %d  , iteration: %d", getClass().getSimpleName(), getSimulationId(),
				getIteration());

		// Schedule the tasks offloading (first batch).
		for (int i = 0; i < Math.min(taskList.size(), SimulationParameters.batchSize); i++) {
			schedule(this, taskList.first().getTime() - simulation.clock(), SEND_TO_ORCH, taskList.first());
			taskList.remove(taskList.first());
		}

		// Schedule the offlaoding of next batch
		if (taskList.size() > 0)
			schedule(this, taskList.first().getTime() - simulation.clock(), NEXT_BATCH);

		// Scheduling the end of the simulation.
		schedule(this, SimulationParameters.simulationDuration, PRINT_LOG);

		// Schedule the update of real-time charts.
		if (SimulationParameters.displayRealTimeCharts && !SimulationParameters.parallelism_enabled)
			scheduleNow(this, UPDATE_REAL_TIME_CHARTS);

		// Show simulation progress.
		scheduleNow(this, SHOW_PROGRESS);

		simLog.printSameLine("Simulation progress : [", "red");
	}

	/**
	 * Processes events or services that are available for the simulation manager.
	 * This method is invoked by the {@link PureEdgeSim} class whenever there is an
	 * event in the deferred queue, which needs to be processed by the entity.
	 * 
	 * @see fi.oulu.fcg.ces.core.simulationengine.SimEntity#processEvent(Event
	 *      ev)
	 *
	 * @param ev information about the event just happened
	 */
	@Override
	public void processEvent(Event ev) {
		Task task = (Task) ev.getData();
		switch (ev.getTag()) {
			case NEXT_BATCH:
				// Schedule this batch.
				for (int i = 0; i < Math.min(taskList.size(), SimulationParameters.batchSize); i++) {
					schedule(this, taskList.first().getTime() - simulation.clock(), SEND_TO_ORCH, taskList.first());
					taskList.remove(taskList.first());
				}
				// Schedule the offloading of next batch
				if (taskList.size() > 0)
					schedule(this, taskList.first().getTime() - simulation.clock(), NEXT_BATCH);
				break;
			case SEND_TO_ORCH:
				// Send the offloading request to the closest orchestrator.
				sendTaskToOrchestrator(task);
				sentTasks++;
				break;

			case SEND_TASK_FROM_ORCH_TO_DESTINATION:
				// The offlaoding decision was made, send the request from the orchestrator to
				// the offloading destination.
				sendFromOrchToDestination(task);
				break;

			case EXECUTE_TASK:
				// Offlaoding request received by the destination, execute the task.
				if (taskFailed(task, 2))
					return;
				task.getOffloadingDestination().submitTask(task);
				break;

			case TRANSFER_RESULTS_TO_ORCH:
				// Task execution finished, transfer the results to the orchestrator.
				finishedTasks.add(task);
				sendResultsToOchestrator(task);
				break;

			case RESULT_RETURN_FINISHED:
				// Results returned to edge device.
				// A duplicated result event must not advance the unique-task completion
				// counter. Otherwise wait-for-all may stop while other task identities are
				// still in flight.
				if (Double.isFinite(task.getTerminalTime()))
					return;
				if (taskFailed(task, 3))
					return;

				if (!terminalizeTask(task))
					return;
				edgeOrchestrator.resultsReturned(task);
				break;

			case SHOW_PROGRESS:
				// Calculate the simulation progress.
				int progress = 0;
				if (simLog.getGeneratedTasks() > 0) {
					progress = 100 * tasksCount / simLog.getGeneratedTasks();
				}
				if (oldProgress != progress) {
					oldProgress = progress;
					if (progress % 10 == 0 || (progress % 10 < 5) && lastWrittenNumber + 10 < progress) {
						lastWrittenNumber = progress - progress % 10;
						if (lastWrittenNumber != 100)
							simLog.printSameLine(" " + lastWrittenNumber + " ", "red");
					} else
						simLog.printSameLine("#", "red");
				}
				simLog.recordQueueSnapshot();
				simLog.writeBinnedMetrics(false); // Periodic real-time update (throttled)
				simLog.printRealTimeMetrics(); // Real-time export for worker
				// Only reschedule if we haven't exceeded the simulation duration
				if (simulation.clock() < SimulationParameters.simulationDuration) {
					schedule(this, SimulationParameters.simulationDuration / 100, SHOW_PROGRESS);
				}
				break;

			case UPDATE_REAL_TIME_CHARTS:
				// Update simulation Map, network utilization, and the other real-time charts.
				simulationVisualizer.updateCharts();

				// Schedule the next update.
				schedule(this, SimulationParameters.chartsUpdateInterval, UPDATE_REAL_TIME_CHARTS);
				break;

			case PRINT_LOG:

				// Whether to wait or not, if some tasks have not been executed yet.
				// Bound the post-arrival drain so a stalled task cannot run forever.
				double maxWaitTime = SimulationParameters.taskDrainDeadline();
				if (SimulationParameters.waitForAllTasksToFinish
						&& tasksCount < simLog.getGeneratedTasks()
						&& simulation.clock() < maxWaitTime) {
					schedule(this, Math.min(5, maxWaitTime - simulation.clock()), PRINT_LOG);
					break;
				}

				simLog.printSameLine(" 100% ]", "red");

				if (SimulationParameters.displayRealTimeCharts && !SimulationParameters.parallelism_enabled) {

					// Close real time charts after the end of the simulation.
					if (SimulationParameters.autoCloseRealTimeCharts)
						simulationVisualizer.close();
					try {
						// Save those charts in bitmap and vector formats.
						if (SimulationParameters.saveCharts)
							simulationVisualizer.saveCharts();
					} catch (IOException e) {
						e.printStackTrace();
					}
				}
				// Show results and stop the simulation.
				simLog.showIterationResults(finishedTasks);

				// Terminate the simulation.
				simulation.terminate();
				break;
			default:
				simLog.print("%s - Unknown event type", this.getClass().getSimpleName());
				break;
		}

	}

	/**
	 * Returns the task execution results to the orchestrator.
	 *
	 * @param task The task that has been executed.
	 */
	protected void sendResultsToOchestrator(Task task) {
		if (taskFailed(task, 2))
			return;
		// If the task was offloaded
		if (task.getEdgeDevice() != task.getOffloadingDestination())
			scheduleNow(getNetworkModel(), NetworkModel.SEND_RESULT_TO_ORCH, task);
		else // The task has been executed locally / no offloading
			scheduleNow(this, RESULT_RETURN_FINISHED, task);

		// Update tasks execution and waiting delays
		simLog.getTasksExecutionInfos(task);
	}

	/**
	 * Sends the task from the orchestrator to the offloading destination.
	 *
	 * @param task The task that has been offlaoded.
	 */
	protected void sendFromOrchToDestination(Task task) {
		if (taskFailed(task, 1))
			return;

		// If the application is not placed yet.
		if (!task.getEdgeDevice().isApplicationPlaced()) {
			// Find the best resource node for executing the task.
			edgeOrchestrator.orchestrate(task);

			// Stop if no resource is available for this task, the offloading is failed.
			if (task.getOffloadingDestination() == ComputingNode.NULL) {

				task.setFailureReason(Task.FailureReason.NO_OFFLOADING_DESTINATIONS);
				// Admission rejection is a terminal outcome, not unfinished work.
				if (terminalizeTask(task))
					simLog.incrementTasksFailedLackOfRessources(task);
				return;
			}

		} else
			// The application has already been placed, so send the task directly to that
			// computing node.
			task.setOffloadingDestination(task.getEdgeDevice().getApplicationPlacementLocation());

		simLog.taskSentFromOrchToDest(task);

		// Send the task from the orchestrator to the destination
		scheduleNow(getNetworkModel(), NetworkModel.SEND_REQUEST_FROM_ORCH_TO_DESTINATION, task);

	}

	/**
	 * Sends the task to the orchestrator in order to make the offloading decision.
	 *
	 * @param task The task that needs to be offloaded.
	 */
	protected void sendTaskToOrchestrator(Task task) {
		if (taskFailed(task, 0))
			return;

		if (SimulationParameters.enableOrchestrators)
			task.setOrchestrator(task.getEdgeDevice().getOrchestrator());
		simLog.incrementTasksSent();

		scheduleNow(networkModel, NetworkModel.SEND_REQUEST_FROM_DEVICE_TO_ORCH, task);
	}

	/**
	 * Used to get the task failure rate.
	 * 
	 * @return The failure rate.
	 */
	public double getFailureRate() {
		double result = ((double) failedTasksCount * 100) / Math.max(1, sentTasks);
		failedTasksCount = 0;
		sentTasks = 0;
		return result;
	}

	/**
	 * Sets the task as failed and provides the reason of failure.
	 *
	 * @param task  The task that has been offloaded.
	 * @param phase At which phase the task has been failed.
	 * 
	 * @return task execution status.
	 */
	public boolean taskFailed(Task task, int phase) {
		if (task.getFailureReason() != null) {
			return setFailed(task, phase);
		}
		// task not generated because device died
		if (task.getEdgeDevice().isDead()) {
			simLog.incrementFailedBeacauseDeviceDead(task);
			task.setFailureReason(Task.FailureReason.FAILED_BECAUSE_DEVICE_DEAD);
			return setFailed(task, phase);
		}
		// or if the orchestrator died
		if (phase == 1 && task.getOrchestrator() != ComputingNode.NULL && task.getOrchestrator().isDead()) {
			task.setFailureReason(Task.FailureReason.FAILED_BECAUSE_DEVICE_DEAD);
			simLog.incrementFailedBeacauseDeviceDead(task);
			return setFailed(task, phase);
		}
		// or the destination device is dead
		if (phase == 2 && ((ComputingNode) task.getOffloadingDestination()).isDead()) {
			task.setFailureReason(Task.FailureReason.FAILED_BECAUSE_DEVICE_DEAD);
			simLog.incrementFailedBeacauseDeviceDead(task);
			return setFailed(task, phase);
		}
		// If storage and ram are not sufficient to perform the task
		if (phase == 2 && (task.getOffloadingDestination().getAvailableStorage() < task.getContainerSizeInMBytes()
				|| (task.hasExplicitWorkingRam()
                    ? (task.getOffloadingDestination() instanceof fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode node
                        ? node.getWorkingMemoryCapacityMBytes() : task.getOffloadingDestination().getRamCapacity()) < task.getWorkingRamInMBytes()
                    : task.getOffloadingDestination().getAvailableRam() < task.getWorkingRamInMBytes()))) {
			task.setFailureReason(Task.FailureReason.INSUFFICIENT_RESOURCES);
			simLog.incrementTasksFailedLackOfRessources(task);
			return setFailed(task, phase);
		}
		// A simple representation of task failure due to
		// device mobility, if the offloading destination location doesn't match
		// the edge device location (that generated this task)
		if (phase == 1 && task.getOrchestrator() != ComputingNode.NULL
				&& task.getOrchestrator().getType() != SimulationParameters.TYPES.CLOUD
				&& !sameLocation(task.getEdgeDevice(), task.getOrchestrator())) {
			task.setFailureReason(Task.FailureReason.FAILED_DUE_TO_DEVICE_MOBILITY);
			simLog.incrementTasksFailedMobility(task);
			return setFailed(task, phase);
		}
		if (phase == 2 && task.getOffloadingDestination() != ComputingNode.NULL
				&& task.getOffloadingDestination().getType() != SimulationParameters.TYPES.CLOUD
				&& !sameLocation(task.getEdgeDevice(), task.getOrchestrator())
				&& !sameLocation(task.getOrchestrator(), task.getOffloadingDestination())) {
			task.setFailureReason(Task.FailureReason.FAILED_DUE_TO_DEVICE_MOBILITY);
			simLog.incrementTasksFailedMobility(task);
			return setFailed(task, phase);
		}
		// The task is failed due to long delay
		if (phase == 3 && task.getTotalDelay() >= task.getMaxLatency()) {
			task.setFailureReason(Task.FailureReason.FAILED_DUE_TO_LATENCY);
			simLog.incrementTasksFailedLatency(task);
			return setFailed(task, phase);
		}
		return false;
	}

	/**
	 * Sets the task as failed.
	 *
	 * @param task  The task that has been offloaded.
	 * @param phase
	 */
	protected boolean setFailed(Task task, int phase) {
		if (!terminalizeTask(task))
			return true;

		// Keep record of the failed and returned tasks
		failedTasksCount++;

		// Since the task has been failed, its application should be placed on another
		// location next time, to avoid the failure of future tasks
		// So, let's tell the orchestrator that the application is no more placed and it
		// should find another location for future tasks.
		task.getEdgeDevice().setApplicationPlaced(false);

		// Return the execution results, only if the task has been sent to the
		// orchestrator previously.
		if (phase > 1)
			edgeOrchestrator.resultsReturned(task);
		return true;
	}

	/**
	 * Marks one task identity terminal exactly once.
	 *
	 * @return {@code true} only when this call performed the terminal transition
	 */
	protected boolean terminalizeTask(Task task) {
		if (task == null)
			throw new IllegalArgumentException("Cannot terminalize a null task");
		if (Double.isFinite(task.getTerminalTime()))
			return false;
		task.setTerminalTime(simulation.clock());
		task.finalizeActiveNetworkPhases(simulation.clock());
		tasksCount++;
		return true;
	}

	/**
	 * Checks if computing nodes can communicate directly (1 hop).
	 * 
	 * @return true if these computing nodes can communicate through a single hop.
	 */
	protected boolean sameLocation(ComputingNode Dev1, ComputingNode Dev2) {
		if (Dev1.getType() == TYPES.CLOUD || Dev2.getType() == TYPES.CLOUD)
			return true;
		double distance = Dev1.getMobilityModel().distanceTo(Dev2);
		int RANGE = SimulationParameters.edgeDevicesRange;
		if (Dev1.getType() != Dev2.getType()) // One of them is an edge data center and the other is an edge device
			RANGE = SimulationParameters.edgeDataCentersRange;
		return (distance < RANGE);
	}

	/**
	 * Defines the logic to be performed by the simulation manager when the
	 * simulation starts.
	 */
	@Override
	public void onSimulationEnd() {
		// Do something when the simulation finishes.
	}

}
