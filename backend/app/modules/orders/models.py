from app.db.base import Base


class Order(Base):
    __table__ = Base.metadata.tables["orders"]


class OrderNumberSequence(Base):
    __table__ = Base.metadata.tables["order_number_sequence"]
