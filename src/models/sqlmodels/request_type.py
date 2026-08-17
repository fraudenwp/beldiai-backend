from sqlmodel import Field, SQLModel

class RequestType(SQLModel, table=True):
    __tablename__ = "request_types"

    id:int | None = Field(default=None, primary_key=True)
    name: str = Field(max_length=100, unique=True, index=True, nullable=False)