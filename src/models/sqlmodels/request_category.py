from sqlmodel import Field, SQLModel

class RequestCategory(SQLModel, table=True):
    __tablename__ = "request_categories"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(max_length=100, unique=True, index=True, nullable=False)