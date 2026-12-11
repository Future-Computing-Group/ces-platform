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
package fi.oulu.fcg.ces.core.datacentersmanager;

import fi.oulu.fcg.ces.core.energy.EnergyModelComputingNode;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

public abstract class EnergyAwareNode extends NetworkingNode {
	protected EnergyModelComputingNode energyModel = EnergyModelComputingNode.NULL;
	protected boolean isDead = false;
	protected double deathTime;
	private double lastEnergyTime;

	protected EnergyAwareNode(SimulationManager simulationManager) {
		super(simulationManager);
	}

	@Override
	protected void updateStatus() {
		// Check if the device is dead
		if (isDead())
			return;
		meterEnergy();

		if (getEnergyModel().isBatteryPowered() && getEnergyModel().getBatteryLevelWattHour() <= 0) {
			setDeath(true, simulationManager.getSimulation().clock());
		}

	}

	@Override
	public void meterEnergy() {
		double now = simulationManager.getSimulation().clock();
		double end = isDead ? Math.min(now, deathTime) : now;
		double elapsed = end - lastEnergyTime;
		if (elapsed < 0 || !Double.isFinite(elapsed)) {
			throw new IllegalStateException("Energy meter clock moved backwards or became nonfinite");
		}
		energyModel.integrateComputeEnergy(elapsed, activeCoreFraction());
		lastEnergyTime = end;
	}

	/** Fraction of cores executing CPU work since the last occupancy change. */
	protected double activeCoreFraction() {
		double cores = getNumberOfCPUCores();
		return cores > 0 ? Math.min(getRunningTasksCount(), cores) / cores : 0;
	}

	@Override
	public void onSimulationEnd() {
		meterEnergy();
	}

	public boolean isDead() {
		return isDead;
	}

	public double getDeathTime() {
		return deathTime;
	}

	protected void setDeath(Boolean dead, double time) {
		isDead = dead;
		deathTime = time;
	}

	public EnergyModelComputingNode getEnergyModel() {
		return energyModel;
	}

	public void setEnergyModel(EnergyModelComputingNode energyModel) {
		this.energyModel = energyModel;
	}

}
