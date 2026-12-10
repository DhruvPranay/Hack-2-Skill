"""The five agents. Each owns one kind of decision and reports it to the feed.

Sentinel watches for danger, Needs turns shortages and SOS messages into orders,
Supply finds stock, Route keeps trucks on safe roads, and Coordinator matches
orders to trucks and asks a person when it matters.

Claude reads the SOS messages (see sos.py). Everything here is plain rules, and
routes and quantities always come from ordinary algorithms.
"""

from .coordinator import Coordinator
from .needs import Needs
from .route import Route
from .sentinel import Sentinel
from .supply import Supply
from .team import ReliefTeam

__all__ = ["Coordinator", "Needs", "ReliefTeam", "Route", "Sentinel", "Supply"]
