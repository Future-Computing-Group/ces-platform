import { describe, expect, it } from 'vitest';

import type { SharedConfig } from '../../App';
import { addContinuumComponent, moveContinuumComponent, removeContinuumComponent } from './placementEditor';

const config = {
    serverCount: 4,
    customServerCount: 4,
    orchestration: 'EDGE_AND_CLOUD',
    mapWidth: 1000,
    mapLength: 800,
    cloudConfig: { count: 2 },
    networkConfig: {
        man: { bandwidth: 1000, latency: 0.005 },
        wan: { bandwidth: 100, latency: 0.04 },
    },
    placement: {
        coordinateSystem: 'cartesian_meters',
        devices: { mode: 'uniform', zones: [] },
        edgeSites: [],
        cloudRegions: [],
    },
} as unknown as SharedConfig;

describe('placement editor transformations', () => {
    it('adds a weighted device population at a bounded map coordinate', () => {
        const updated = addContinuumComponent(config, 'device-zone', 1200, -10);
        expect(updated.placement.devices.mode).toBe('weighted_zones');
        expect(updated.placement.devices.zones[0]).toMatchObject({ x: 1000, y: 0, weight: 1 });
    });

    it('reactivates a saved uniform placement without duplicating its first zone', () => {
        const withSavedZone = {
            ...config,
            placement: {
                ...config.placement,
                devices: {
                    mode: 'uniform' as const,
                    zones: [{ id: 'saved', name: 'Saved', x: 1, y: 1, radius: 50, weight: 1 }],
                },
            },
        };
        const updated = addContinuumComponent(withSavedZone, 'device-zone', 200, 300);
        expect(updated.placement.devices.zones).toHaveLength(1);
        expect(updated.placement.devices.zones[0]).toMatchObject({ id: 'saved', x: 200, y: 300 });
    });

    it('partitions rather than duplicates the fixed Edge server pool', () => {
        const local = addContinuumComponent(config, 'local-edge', 200, 300);
        const regional = addContinuumComponent(local, 'regional-edge', 700, 500);
        expect(regional.placement.edgeSites).toHaveLength(2);
        expect(regional.placement.edgeSites.reduce((sum, site) => sum + site.serverCount, 0)).toBe(4);
        expect(regional.placement.edgeSites[1].tier).toBe('REGIONAL_EDGE');
    });

    it('moves spatial components and clamps them to the physical map', () => {
        const local = addContinuumComponent(config, 'local-edge');
        const updated = moveContinuumComponent(local, 'local-edge', local.placement.edgeSites[0].id, -1, 900);
        expect(updated.placement.edgeSites[0]).toMatchObject({ x: 0, y: 800 });
    });

    it('reassigns capacity and Cloud gateways when an Edge site is removed', () => {
        const local = addContinuumComponent(config, 'local-edge');
        const regional = addContinuumComponent(local, 'regional-edge');
        const cloud = addContinuumComponent(regional, 'cloud-region');
        const removedId = regional.placement.edgeSites[0].id;
        const updated = removeContinuumComponent(cloud, 'local-edge', removedId);
        expect(updated.placement.edgeSites).toHaveLength(1);
        expect(updated.placement.edgeSites[0].serverCount).toBe(4);
        expect(updated.placement.cloudRegions[0].gatewaySiteId).toBe(updated.placement.edgeSites[0].id);
    });

    it('uses the existing generic Cloud capacity for the first named region', () => {
        const first = addContinuumComponent(config, 'cloud-region');
        expect(first.cloudConfig.count).toBe(2);
        expect(first.placement.cloudRegions[0].serverCount).toBe(2);
        const second = addContinuumComponent(first, 'cloud-region');
        expect(second.cloudConfig.count).toBe(3);
        expect(second.placement.cloudRegions.reduce((sum, region) => sum + region.serverCount, 0)).toBe(3);
    });
});
