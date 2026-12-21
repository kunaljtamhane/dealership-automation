from dataclasses import dataclass, field


@dataclass(frozen=True)
class Customer:
    """Customer information used for inquiry forms."""

    first_name: str
    last_name: str
    email: str = field(repr=False)
    phone: str = field(repr=False)
    zip_code: str = field(repr=False)
    message: str = field(repr=False)
    contact_method: str = "Email"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def get_field_values(self) -> dict[str, str]:
        """Return values matching the field mapping schema."""

        return {
            "first_name": self.first_name,
            "last_name": self.last_name,
            "full_name": self.full_name,
            "email": self.email,
            "phone": self.phone,
            "zip_code": self.zip_code,
            "message": self.message,
            "contact_method": self.contact_method,
        }


# Synthetic information for local testing only.
TEST_CUSTOMER = Customer(
    first_name="Alex",
    last_name="Test",
    email="alex.test@example.com",
    phone="3125550142",
    zip_code="60540",
    message="I am interested in this vehicle.",
    contact_method="Email",
)

# Shared by the offline CLI preview and the authorized submission workflow.
TEST_LEAD = Customer(
    first_name="Test",
    last_name="Lead",
    email="test.lead@example.com",
    phone="3125550142",
    zip_code="60540",
    message="Automated test inquiry for this vehicle. Please disregard. No follow-up requested.",
)
