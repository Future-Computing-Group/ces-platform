package fi.oulu.fcg.ces.core.simulationmanager;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.List;

import org.junit.Test;

import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;

public class SimLogTaskOutcomeTest {

	/**
	 * Four tasks are sent to an edge data center: one succeeds, one fails and two
	 * are still in flight when the run stops (right-censored). Only the terminal
	 * success counts as a success.
	 */
	@Test
	public void rightCensoredTasksAreNotCountedAsSuccesses() {
		SimLog log = new SimLog("task-outcome-test", true);
		CesSimulationManager manager = new CesSimulationManager(
				log, new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
		CesExecutionNode edge = new CesExecutionNode(manager, 1000.0, 1, 10_000.0, 4_096.0);
		edge.setType(SimulationParameters.TYPES.EDGE_DATACENTER);

		Task succeeded = sentTask(log, edge, 1);
		succeeded.setStatus(Task.Status.SUCCESS);
		succeeded.setTerminalTime(1.0);
		Task failed = sentTask(log, edge, 2);
		failed.setStatus(Task.Status.FAILED);
		failed.setTerminalTime(1.0);
		log.incrementTasksFailedLackOfRessources(failed);
		sentTask(log, edge, 3);
		sentTask(log, edge, 4);
		log.setGeneratedTasks(4);

		log.printTasksRelatedResults();

		List<String> header = List.of(log.getResultsList().get(0).split(",", -1));
		List<String> row = List.of(log.getResultsList().get(1).split(",", -1));
		assertEquals("1", row.get(header.indexOf("Tasks successfully executed")));
		assertEquals("4", row.get(header.indexOf("Total tasks executed (Edge)")));
		assertEquals("1", row.get(header.indexOf("Tasks successfully executed (Edge)")));
		assertEquals(2, log.taskOutcomes(Double.POSITIVE_INFINITY).rightCensored());
		assertEquals(25.0, log.successRatePercent(), 1e-12);
		assertTrue(header.contains("Right-censored tasks"));
	}

	private static Task sentTask(SimLog log, CesExecutionNode destination, int id) {
		DefaultTask task = new DefaultTask(id);
		task.setTime(0.0);
		task.setOffloadingDestination(destination);
		log.registerTask(task);
		log.incrementTasksSent();
		log.taskSentFromOrchToDest(task);
		return task;
	}
}
