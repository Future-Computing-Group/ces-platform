import random
import math
from abc import ABC, abstractmethod
from typing import Protocol, Sequence, TypeVar


T = TypeVar("T")


class RandomSource(Protocol):
    """Small random API used by topology strategies.

    Accepting an explicit source keeps concurrent requests independent and
    makes a topology reproducible from its declared experiment seed.
    """

    def random(self) -> float:
        ...

    def sample(self, population: Sequence[T], k: int) -> list[T]:
        ...

def euc_dist(node0, node1):
    return math.sqrt((node0[0] - node1[0])**2 + (node0[1] - node1[1])**2)

def get_cumulative_sum(weights):
    total_sum = sum(weights)
    if total_sum == 0:
        return [1.0 / len(weights)] * len(weights)
    normalized_weights = [weight/total_sum for weight in weights]
    cum_sum = [normalized_weights[0]]
    for i in range(1, len(normalized_weights)):
        cum_sum.append(cum_sum[i-1] +  normalized_weights[i])
    return cum_sum

def get_sample_index(cum_sum, rng: RandomSource):
    r = rng.random()
    for i, value in enumerate(cum_sum):
        if r <= value: 
            return i
    return len(cum_sum) - 1

def get_node_degrees(locations, connections):
    degrees = {node: 0 for node in locations}
    for n0, n1 in connections:
        degrees[n0] += 1
        degrees[n1] += 1
    return degrees

def get_AP_locations_hex(area_width, area_length, coverage):
    '''
    Calculate AP locations in a grid of regular hexagon cells.
    '''
    r = math.sqrt(3)/2 * coverage 
    y_transition = round(2*r) 
    ap_y_count = math.ceil(area_length / y_transition) 
    x_transition = math.floor(1.5*coverage) 
    ap_x_count = math.ceil(area_width / x_transition) 
    x_offset = round( (area_width - ((ap_x_count - 1)*x_transition)) / 2)
    y_offset = round( (area_length - ((ap_y_count - 1)*y_transition)) / 2)
    
    coords = [] 
    for xi in range(ap_x_count):
        x = xi * x_transition + x_offset 
        x = max(0, min(area_width, x))
        if xi % 2 == 0: 
            coords.extend([(x, max(0, min(area_length, yi * y_transition + y_offset))) for yi in range(ap_y_count)])
        else: 
            coords.extend([(x, max(0, min(area_length, yi * y_transition + y_offset + round(r)))) for yi in range(ap_y_count-1)])
    return coords

class LinkStrategy(ABC):
    @abstractmethod
    def generate_links(self, locations):
        pass

class TreeLinkStrategy(LinkStrategy):
    def __init__(self, kappa=0.5, rng: RandomSource = random):
        self.kappa = kappa
        self.rng = rng

    def generate_links(self, locations):
        locs = locations[:]
        n = len(locs)
        if n < 2: return []
        
        A = [0]*n 
        avg_node_loc = tuple([sum(tup) / n for tup in zip(*locs)]) 
        
        tmp_locs = locs[:]
        for i in range(n):
            distance_weights = []
            for node in tmp_locs:
                dist = euc_dist(node, avg_node_loc)
                distance_weights.append(dist**(-self.kappa)) if dist != 0 else distance_weights.append(1.e-10**(-self.kappa))
            cum_norm_weights = get_cumulative_sum(distance_weights)
            ind = get_sample_index(cum_norm_weights, self.rng)
            A[i] = tmp_locs[ind]
            tmp_locs.remove(tmp_locs[ind])
                    
        connections = []
        for i in range(1,n):
            node0 = A[i] 
            min_dist = math.inf
            connect_to = None 
            for j in range(0,i): 
                node1 = A[j]
                dist = euc_dist(node0, node1)
                if dist < min_dist: 
                    min_dist = dist
                    connect_to = node1
            connections.append([node0, connect_to])
        return connections

class MeshLinkStrategy(LinkStrategy):
    """Link every pair of access points closer than ``max_dist_factor * coverage``.

    In the hexagonal grid of ``get_AP_locations_hex`` the nearest neighbours
    are about ``sqrt(3) * coverage`` apart and the next ring ``3 * coverage``,
    so the default factor of 2 links exactly the direct neighbours.
    """

    def __init__(self, coverage, max_dist_factor=2.0, rng: RandomSource = random):
        self.coverage = coverage
        self.max_dist_factor = max_dist_factor
        self.rng = rng

    def generate_links(self, locations):
        if not locations: return []
        max_dist = self.coverage * self.max_dist_factor
        connections = []
        n = len(locations)
        for i in range(n):
            for j in range(i + 1, n):
                dist = euc_dist(locations[i], locations[j])
                if dist < max_dist:
                    connections.append([locations[i], locations[j]])

        if not connections and n > 1:
            return TreeLinkStrategy(rng=self.rng).generate_links(locations)
        return connections


class PlacementStrategy(ABC):
    @abstractmethod
    def place_servers(self, locations, connections, server_count):
        pass

class DegreePlacementStrategy(PlacementStrategy):
    def __init__(self, theta=None, rng: RandomSource = random):
        self.theta = theta
        self.rng = rng

    def place_servers(self, locations, connections, server_count):
        theta = self.theta
        if theta is None:
            theta = 3 if server_count > 50 else 5
            
        degrees = get_node_degrees(locations, connections)
        locs = locations[:] 
        degree_weights = [d**(theta) for d in [degrees[l] for l in locs]] 
        
        server_locations = []
        while len(server_locations) < server_count and locs:
            cum_sum = get_cumulative_sum(degree_weights) 
            i = get_sample_index(cum_sum, self.rng)
            server_locations.append(locs[i]) 
            del degree_weights[i]
            del locs[i]
        return server_locations

class RandomPlacementStrategy(PlacementStrategy):
    def __init__(self, rng: RandomSource = random):
        self.rng = rng

    def place_servers(self, locations, connections, server_count):
        return self.rng.sample(locations, min(server_count, len(locations)))


def generate_topology(
    width=1100,
    length=1100,
    coverage=45,
    server_count=20,
    link_strategy='tree',
    placement_strategy='degree',
    seed=None,
):
    """
    Generate dynamic AP locations, links, and server placements using specified strategies.
    """
    coords = get_AP_locations_hex(width, length, coverage)
    rng: RandomSource = random.Random(seed) if seed is not None else random
    
    if server_count > len(coords):
        raise ValueError(
            f"Requested {server_count} servers, but a {width} x {length} m map with "
            f"{coverage} m coverage has only {len(coords)} access points"
        )

    if link_strategy == 'mesh':
        ls = MeshLinkStrategy(coverage, rng=rng)
    elif link_strategy == 'tree':
        ls = TreeLinkStrategy(rng=rng)
    else:
        raise ValueError(f"Unknown link strategy {link_strategy!r}; expected tree or mesh")

    if placement_strategy == 'random':
        ps = RandomPlacementStrategy(rng=rng)
    elif placement_strategy == 'degree':
        ps = DegreePlacementStrategy(rng=rng)
    else:
        raise ValueError(
            f"Unknown placement strategy {placement_strategy!r}; expected degree or random"
        )

    connections = ls.generate_links(coords)
    servers = ps.place_servers(coords, connections, server_count)

    return coords, servers, connections
