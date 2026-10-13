package fi.oulu.fcg.ces.core.simulationmanager;

import static org.junit.Assert.assertEquals;

import java.util.List;

import org.junit.Test;

import fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;

public class SimLogQueueWorkloadTest {

	@Test
	public void captureWorkloadSeparatesQueuedAndRunningMiWithoutRounding() {
		SimLog log = new SimLog("queue-workload-test", false);
		CesSimulationManager manager = new CesSimulationManager(
				log, new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
		TestComputingNode node = new TestComputingNode(manager);
		node.enqueue(task(1, 150.25));
		node.enqueue(task(2, 249.75));
		node.setRunningWork(1, 325.5);

		SimLog.QueueWorkloadSnapshot snapshot = SimLog.captureWorkload(List.of(node));

		assertEquals(1, snapshot.getNodeCount());
		assertEquals(2, snapshot.getQueuedTasks());
		assertEquals(400.0, snapshot.getQueuedMi(), 1e-9);
		assertEquals(1, snapshot.getRunningTasks());
		assertEquals(325.5, snapshot.getRunningMi(), 1e-9);
		assertEquals(2000.0, snapshot.getServiceCapacityMips(), 1e-9);
	}

	private static DefaultTask task(int id, double lengthMi) {
		DefaultTask task = new DefaultTask(id);
		task.setLength(lengthMi);
		return task;
	}

	private static final class TestComputingNode extends DefaultComputingNode {
		private TestComputingNode(CesSimulationManager manager) {
			super(manager, 1000.0, 2, 10_000.0, 4_096.0);
		}

		private void enqueue(DefaultTask task) {
			tasksQueue.add(task);
		}

		private void setRunningWork(int taskCount, double workloadMi) {
			runningTasksCount = taskCount;
			tasks = workloadMi;
		}
	}
}
