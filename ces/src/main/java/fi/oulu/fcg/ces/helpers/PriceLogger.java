package fi.oulu.fcg.ces.helpers;

import java.io.BufferedWriter;
import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.text.DecimalFormat;
import java.text.DecimalFormatSymbols;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

import org.nd4j.linalg.api.ndarray.INDArray;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.agents.PricingAgent;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.defaultclasses.CesComputingNode;
import fi.oulu.fcg.ces.economics.ProviderEconomics;

/**
 * Logs the prices, profits, states and cumulative return of a pricing agent
 * into a CSV file.
 * Now supports live streaming by flushing periodically during simulation.
 *
 * @see CesComputingNode
 * @see PricingAgent
 *
 * @author Henna Kokkonen, Nam Do
 *
 */
public class PriceLogger {

	protected ArrayList<String> priceLog = new ArrayList<String>();
	protected DecimalFormat decimalFormat;
	protected String serverName;
	protected String providerId;
	protected ProviderEconomics economics;
	protected String simStartTime;
	protected SimulationManager simulationManager;
	protected double cumulativeProfit = 0.0;

	// Live streaming configuration
	private static final int FLUSH_INTERVAL_LINES = 10; // Flush every N lines
	private static final double FLUSH_INTERVAL_TIME = 60.0; // Flush every N simulation seconds
	private int linesSinceFlush = 0;
	private double lastFlushTime = 0.0;
	private boolean headerWritten = false;
	private String cachedPathName = null;
	private double lastLoggedTime = Double.NEGATIVE_INFINITY;
	private static final double LOG_TIME_EPSILON = 1e-9;

	/**
	 * Initialize a price logger.
	 *
	 * @param simulationManager The simulation manager that links between the
	 *                          different modules
	 * @param serverName        The unique name of the server node to which the
	 *                          PriceLogger instance belongs
	 */
	public PriceLogger(SimulationManager simulationManager, String serverName) {
		this(simulationManager, "LEGACY", serverName, CesSimulationParameters.providerEconomics);
	}

	public PriceLogger(SimulationManager simulationManager, String providerId, String serverName,
			ProviderEconomics economics) {
		this.simulationManager = simulationManager;
		this.simStartTime = simulationManager.getSimulationLogger().getSimStartTime();
		this.serverName = serverName;
		this.providerId = providerId;
		this.economics = economics;

		DecimalFormatSymbols otherSymbols = new DecimalFormatSymbols(Locale.GERMAN);
		otherSymbols.setDecimalSeparator('.'); // use the dot "." as separation symbol, since the comma "," is used in
												// CSV files as a separator
		this.decimalFormat = new DecimalFormat("0.############", otherSymbols);

		if (SimulationParameters.saveLog) {
			// Write header immediately to create the file for live streaming.
			initializeLogFile();
		}
	}

	/**
	 * Initialize the log file with header for live streaming.
	 */
	private void initializeLogFile() {
		try {
			String pathName = getPathName(".csv");
			this.cachedPathName = pathName;

			// Create file with header immediately
			File file = new File(pathName);
			if (!file.exists()) {
				try (BufferedWriter writer = new BufferedWriter(new FileWriter(pathName))) {
					writer.write("ProviderId,PricingGroup,SimTime,Price,PostedTariffPerGI,Currency,MaxTariffPerGI,"
							+ "ElectricityPricePerKWh,PowerUsageEffectiveness,Profit,CumulativeProfit,State,"
							+ "AdmittedTasks,AdmittedMI,SuccessfulTasks,FailedTasks,RightCensoredTasks,"
							+ "SuccessfulMI,ExecutedMI,RealizedRevenue,AverageContractedTariffPerGI,"
							+ "ComputeEnergyKWh,IdleEnergyKWh,ComputeEnergyCost,IdleEnergyCost,NetworkCost,"
							+ "InfrastructureCost,SLAPenaltyCost,VariableOperatingCost,FixedOperatingCost,"
							+ "TotalCost,MarginalProfit");
					writer.newLine();
				}
			}
			this.headerWritten = true;
		} catch (IOException e) {
			System.err.println(
					"Warning: Could not initialize price log file for " + this.serverName + ": " + e.getMessage());
		}
	}

	/**
	 * Adds a line to the price log. Records the price, profit and state of the past
	 * price slot,
	 * as well as the total cumulative profit up to the current simulation time.
	 * Now flushes periodically for live streaming support.
	 *
	 * @param simTime The current simulation time
	 * @param price   The price used during the slot
	 * @param profit  The profit gained during the slot
	 * @param state   The state at the beginning of the slot
	 */
	public void addLine(double simTime, float price, double profit, INDArray state) {
		if (state == null) {
			return;
		}
		addLine(simTime, price, profit, null, Arrays.toString(state.data().asFloat()).replace(",", ";"));
	}

	/**
	 * Adds a line using a plain Java state vector. This keeps non-RL pricing models
	 * independent of the ND4J native backend.
	 */
	public void addLine(double simTime, float price, double profit, float[] state) {
		if (state == null) {
			return;
		}
		addLine(simTime, price, profit, null, Arrays.toString(state).replace(",", ";"));
	}

	public void addLine(double simTime, float price, PricingSlotAccounting accounting, INDArray state) {
		if (state == null) {
			return;
		}
		addLine(simTime, price, accounting.netProfit(), accounting,
				Arrays.toString(state.data().asFloat()).replace(",", ";"));
	}

	public void addLine(double simTime, float price, PricingSlotAccounting accounting, float[] state) {
		if (state == null) {
			return;
		}
		addLine(simTime, price, accounting.netProfit(), accounting,
				Arrays.toString(state).replace(",", ";"));
	}

	private void addLine(double simTime, float price, double profit, PricingSlotAccounting accounting,
			String stateStr) {
		if (!SimulationParameters.saveLog) {
			return;
		}

		// Completion-time accounting can legitimately close a final drain interval
		// after the workload-generation horizon. Preserve that real timestamp so the
		// entry is neither collapsed onto nor silently discarded as a duplicate of the
		// horizon row.
		double effectiveTime = simTime;
		if (!Double.isFinite(effectiveTime) || effectiveTime < 0.0) {
			throw new IllegalArgumentException("Price-log time must be finite and non-negative");
		}
		if (effectiveTime + LOG_TIME_EPSILON < lastLoggedTime) {
			throw new IllegalStateException("Price-log time moved backwards");
		}
		if (effectiveTime <= lastLoggedTime + LOG_TIME_EPSILON && accounting == null) {
			return;
		}

		cumulativeProfit += profit;
		double postedTariff = this.economics.tariffPerGi(price);
		String accountingColumns = accounting == null
				? ",,,,,,,,,,,,,,,,,,,,"
				: "," + accounting.admittedTasks()
						+ "," + decimalFormat.format(accounting.admittedMi())
						+ "," + accounting.successfulTasks()
						+ "," + accounting.failedTasks()
						+ "," + accounting.rightCensoredTasks()
						+ "," + decimalFormat.format(accounting.successfulMi())
						+ "," + decimalFormat.format(accounting.executedMi())
						+ "," + decimalFormat.format(accounting.realizedRevenue())
						+ "," + decimalFormat.format(accounting.averageContractedTariffPerGi())
						+ "," + decimalFormat.format(accounting.computeEnergyKWh())
						+ "," + decimalFormat.format(accounting.idleEnergyKWh())
						+ "," + decimalFormat.format(accounting.computeEnergyCost())
						+ "," + decimalFormat.format(accounting.idleEnergyCost())
						+ "," + decimalFormat.format(accounting.networkCost())
						+ "," + decimalFormat.format(accounting.infrastructureCost())
						+ "," + decimalFormat.format(accounting.slaPenaltyCost())
						+ "," + decimalFormat.format(accounting.variableOperatingCost())
						+ "," + decimalFormat.format(accounting.fixedOperatingCost())
						+ "," + decimalFormat.format(accounting.totalCost())
						+ "," + decimalFormat.format(accounting.marginalProfit());
		priceLog.add(this.providerId + "," + this.serverName + ","
				+ decimalFormat.format(effectiveTime) + "," + price + ","
				+ decimalFormat.format(postedTariff) + ","
				+ this.economics.currencyCode() + ","
				+ decimalFormat.format(this.economics.maxTariffPerGi()) + ","
				+ decimalFormat.format(this.economics.electricityPricePerKWh()) + ","
				+ decimalFormat.format(this.economics.powerUsageEffectiveness()) + ","
				+ profit + "," + cumulativeProfit + "," + stateStr + accountingColumns);
		lastLoggedTime = effectiveTime;
		linesSinceFlush++;

		// Check if we should flush for live streaming
		boolean shouldFlush = linesSinceFlush >= FLUSH_INTERVAL_LINES
				|| (effectiveTime - lastFlushTime) >= FLUSH_INTERVAL_TIME;

		if (shouldFlush && !priceLog.isEmpty()) {
			try {
				flushToFile();
				lastFlushTime = effectiveTime;
			} catch (IOException e) {
				// Non-fatal: just log warning and continue
				System.err.println("Warning: Could not flush price log: " + e.getMessage());
			}
		}
	}

	/**
	 * Flush buffered log entries to the file for live streaming.
	 */
	private void flushToFile() throws IOException {
		if (priceLog.isEmpty())
			return;

		String pathName = (cachedPathName != null) ? cachedPathName : getPathName(".csv");

		try (BufferedWriter bufferedWriter = new BufferedWriter(new FileWriter(pathName, true))) {
			for (String str : priceLog) {
				bufferedWriter.append(str);
				bufferedWriter.newLine();
			}
		}
		priceLog.clear();
		linesSinceFlush = 0;
	}

	/**
	 * Saves any remaining log entries into the CSV file.
	 *
	 * @throws IOException
	 */
	public void saveLog() throws IOException {
		if (!SimulationParameters.saveLog) {
			priceLog.clear();
			linesSinceFlush = 0;
			return;
		}

		// Flush any remaining entries
		if (!priceLog.isEmpty()) {
			flushToFile();
		}
	}

	/**
	 * Creates a path name for saving the price log.
	 * <p>
	 * The created path to the price log file is
	 * <outputFolder>/<simulationStartTime>/Pricelogs_<simulationScenario>/<serverName>_log.<extension>.
	 * outputFolder is specified by {@link CesSimulationParameters#outputFolder}.
	 *
	 * @param extension The file extension to use
	 * @return
	 */
	protected String getPathName(String extension) {
		Scenario scenario = this.simulationManager.getScenario();
		String scenarioName = "scenario_"
				+ scenario.getStringOrchAlgorithm() + "_"
				+ scenario.getStringOrchArchitecture() + "_"
				+ scenario.getDevicesCount();

		String outputFilePathName = SimulationParameters.outputFolder + "/" + simStartTime
				+ "/Pricelogs_" + scenarioName;
		new File(outputFilePathName).mkdirs();
		outputFilePathName += "/" + serverName + "_log";

		return outputFilePathName + extension;
	}

	protected void writeFile(String pathName, List<String> lines) throws IOException {
		try (BufferedWriter bufferedWriter = new BufferedWriter(new FileWriter(pathName, true))) {
			for (String str : lines) {
				bufferedWriter.append(str);
				bufferedWriter.newLine();
			}
			lines.clear();
		} catch (IOException e) {
			throw new IOException("IOException occurred while saving the price log for edge server " + this.serverName,
					e);
		}
	}

	protected List<String> getPriceLog() {
		return this.priceLog;
	}

	/**
	 * Get the current cumulative profit.
	 * 
	 * @return The cumulative profit so far
	 */
	public double getCumulativeProfit() {
		return this.cumulativeProfit;
	}
}
