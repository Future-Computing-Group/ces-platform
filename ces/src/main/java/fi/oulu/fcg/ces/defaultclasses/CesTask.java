package fi.oulu.fcg.ces.defaultclasses;

import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;

/**
 * Extends the {@link DefaultTask} class by adding information about the task's intermediate offloading
 * destination (which must be a cluster head). This information is mainly relevant for hybrid control
 * topology, where the cluster head orchestrates the task inside a cluster.
 *
 * @see CesSimulationManager
 * @see CesOrchestrator
 *
 * @author Henna Kokkonen
 *
 */
public class CesTask extends DefaultTask {

	protected ComputingNode intermediateComputingNode = ComputingNode.NULL;
	private CesComputingNode pricingProvider;
	private String contractedProviderId;
	private double contractedPriceAction;
	private double contractedTariffPerGi;
	private double contractedGrossCharge;
	private double contractedMi;
	private double pricingAdmissionTime;
	private long pricingCohortId = -1L;
	private boolean providerAccountingFinalized;
	private boolean executionStarted;
	private boolean executionFinished;

	public CesTask(int id) {
		super(id);
	}

	public ComputingNode getIntermediateOffloadingDestination() {
		return intermediateComputingNode;
	}

	public void setIntermediateOffloadingDestination(ComputingNode intermediatePlacementLocation) {
		this.intermediateComputingNode = intermediatePlacementLocation;
	}

	/**
	 * Attaches the immutable edge-provider contract selected when the task is
	 * admitted. A task may have at most one provider contract.
	 */
	void bindPricingContract(CesComputingNode provider, double priceAction, double tariffPerGi,
			double grossCharge, double admissionTime, long cohortId) {
		if (provider == null) {
			throw new IllegalArgumentException("Pricing provider cannot be null");
		}
		if (this.pricingProvider != null) {
			throw new IllegalStateException("Task " + getId() + " already has a pricing contract");
		}
		if (!Double.isFinite(priceAction) || priceAction < 0.0 || priceAction > 1.0) {
			throw new IllegalArgumentException("Contracted price action must be finite and in [0,1]");
		}
		if (!Double.isFinite(tariffPerGi) || tariffPerGi < 0.0) {
			throw new IllegalArgumentException("Contracted tariff must be finite and non-negative");
		}
		if (!Double.isFinite(grossCharge) || grossCharge < 0.0) {
			throw new IllegalArgumentException("Contracted gross charge must be finite and non-negative");
		}
		if (!Double.isFinite(admissionTime) || admissionTime < 0.0) {
			throw new IllegalArgumentException("Pricing admission time must be finite and non-negative");
		}
		double taskMi = getLength();
		if (!Double.isFinite(taskMi) || taskMi < 0.0) {
			throw new IllegalArgumentException("Task length must be finite and non-negative");
		}
		if (cohortId < 0L) {
			throw new IllegalArgumentException("Pricing cohort id cannot be negative");
		}
		this.pricingProvider = provider;
		this.contractedProviderId = provider.getProviderId();
		this.contractedPriceAction = priceAction;
		this.contractedTariffPerGi = tariffPerGi;
		this.contractedGrossCharge = grossCharge;
		this.contractedMi = taskMi;
		this.pricingAdmissionTime = admissionTime;
		this.pricingCohortId = cohortId;
	}

	boolean hasPricingContract() {
		return this.pricingProvider != null;
	}

	CesComputingNode getPricingProvider() {
		return this.pricingProvider;
	}

	/** Administrative provider frozen at admission for auditable settlement. */
	public String getContractedProviderId() {
		return this.contractedProviderId;
	}

	double getContractedPriceAction() {
		return this.contractedPriceAction;
	}

	double getContractedTariffPerGi() {
		return this.contractedTariffPerGi;
	}

	double getContractedGrossCharge() {
		return this.contractedGrossCharge;
	}

	double getContractedMi() {
		return this.contractedMi;
	}

	double getPricingAdmissionTime() {
		return this.pricingAdmissionTime;
	}

	long getPricingCohortId() {
		return this.pricingCohortId;
	}

	boolean hasExecutionStarted() {
		return this.executionStarted;
	}

	boolean hasExecutionFinished() {
		return this.executionFinished;
	}

	@Override
	public void setExecutionStartTime(double clock) {
		super.setExecutionStartTime(clock);
		this.executionStarted = true;
	}

	@Override
	public void setExecutionFinishTime(double clock) {
		super.setExecutionFinishTime(clock);
		this.executionFinished = true;
	}

	boolean isProviderAccountingFinalized() {
		return this.providerAccountingFinalized;
	}

	void finalizeProviderAccounting() {
		if (this.providerAccountingFinalized) {
			throw new IllegalStateException("Provider accounting already finalized for task " + getId());
		}
		this.providerAccountingFinalized = true;
	}
}
