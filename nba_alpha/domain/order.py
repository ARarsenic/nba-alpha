from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal(0)


@dataclass(frozen=True)
class Fill:
    price: Decimal
    shares: Decimal
    fee: Decimal

    @property
    def cost(self):
        return self.price * self.shares + self.fee


@dataclass(frozen=True)
class Estimate:
    status: str
    budget: Decimal
    reference: Decimal
    probability: Decimal
    fills: tuple[Fill, ...] = ()
    fixed: Decimal = ZERO
    entry_depth: Decimal = ZERO
    exit_shares: Decimal = ZERO

    @property
    def shares(self):
        return sum((f.shares for f in self.fills), ZERO)

    @property
    def fee(self):
        return sum((f.fee for f in self.fills), ZERO)

    @property
    def cost(self):
        return sum((f.cost for f in self.fills), self.fixed)

    @property
    def vwap(self):
        return (
            (self.cost - self.fixed - self.fee) / self.shares if self.shares else None
        )

    @property
    def net_edge(self):
        return self.probability - self.cost / self.shares if self.shares else None
