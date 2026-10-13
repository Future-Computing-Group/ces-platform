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
package fi.oulu.fcg.ces.core.network;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

/**
 * A 4G LTE network link.
 */
public class NetworkLinkCellularDown extends NetworkLinkCellular {

	public NetworkLinkCellularDown(ComputingNode src, ComputingNode dst, SimulationManager simulationManager, NetworkLinkTypes type) {
		super(src, dst, simulationManager, type);
		setTraceProfile(SimulationParameters.cellularDownTraceProfile.isEnabled()
				? SimulationParameters.cellularDownTraceProfile
				: SimulationParameters.cellularTraceProfile);

		double energyConsumption = SimulationParameters.cellularDeviceReceptionWattHourPerBit
				+ SimulationParameters.cellularBaseStationWattHourPerBitDownLink;
		if (type == NetworkLinkTypes.WAN) {
			energyConsumption += SimulationParameters.wanWattHourPerBit;
			setLatency(SimulationParameters.wanLatency);
			setBandwidth(Math.min(SimulationParameters.wanBandwidthBitsPerSecond, SimulationParameters.cellularBandwidthBitsPerSecond));
			setTraceProfile(SimulationParameters.wanDownTraceProfile.isEnabled()
					? SimulationParameters.wanDownTraceProfile : SimulationParameters.wanTraceProfile);
		}
		setEnergyModel(new EnergyModelNetworkLink(energyConsumption, this));
	}


}
