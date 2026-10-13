package fi.oulu.fcg.ces.core.simulationmanager;

import static org.junit.Assert.assertEquals;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.List;

import org.junit.Test;

import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

public class SimLogNetworkConservationTest {

	@Test
	public void taskLedgerNetworkTotalIncludesTransactionTransportOverhead() throws Exception {
		DefaultTask task = new DefaultTask(1);
		task.setTime(1.0);
		task.setFileSizeInBits(64L * 8L);
		task.setOutputSizeInBits(1_048_576L * 8L);
		task.setValidationMetadata("object-retrieval", 1_048_576, "a".repeat(64), 0);
		task.addActualNetworkTime(0.108);
		task.setArrivalTime(1.098);
		task.setExecutionStartTime(1.108);
		task.setExecutionFinishTime(1.110);
		// 0.098 s request path + 0.010 s result path = 0.108 s network.
		task.setTerminalTime(1.120);
		task.setStatus(Task.Status.SUCCESS);

		SimLog log = new SimLog("network-conservation-test", false);
		Method method = SimLog.class.getDeclaredMethod("taskLedgerRow", Task.class);
		method.setAccessible(true);
		String row = (String) method.invoke(log, task);
		Field headerField = SimLog.class.getDeclaredField("TASK_LEDGER_HEADER");
		headerField.setAccessible(true);
		List<String> header = List.of(((String) headerField.get(null)).split(",", -1));
		List<String> cells = List.of(row.replace("\"", "").split(",", -1));

		double network = Double.parseDouble(cells.get(header.indexOf("NetworkTotalSeconds")));
		double queue = Double.parseDouble(cells.get(header.indexOf("QueueWaitSeconds")));
		double service = Double.parseDouble(cells.get(header.indexOf("CpuServiceSeconds")));
		double total = Double.parseDouble(cells.get(header.indexOf("TotalLatencySeconds")));
		assertEquals(0.108, network, 1e-12);
		assertEquals(total, network + queue + service, 1e-12);
	}
}
