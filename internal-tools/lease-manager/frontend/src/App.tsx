import { NavLink, Route, Routes } from "react-router-dom";
import PropertiesPage from "./pages/PropertiesPage";
import AddTenantPage from "./pages/AddTenantPage";
import GenerateLeasePage from "./pages/GenerateLeasePage";
import LeasesPage from "./pages/LeasesPage";

export default function App() {
  return (
    <div className="app">
      <nav className="nav">
        <span className="brand">Lease Manager</span>
        <NavLink to="/" end>
          Properties
        </NavLink>
        <NavLink to="/add-tenant">Add Tenant</NavLink>
        <NavLink to="/generate-lease">Generate Lease</NavLink>
        <NavLink to="/leases">Leases</NavLink>
      </nav>
      <main className="content">
        <Routes>
          <Route path="/" element={<PropertiesPage />} />
          <Route path="/add-tenant" element={<AddTenantPage />} />
          <Route path="/generate-lease" element={<GenerateLeasePage />} />
          <Route path="/leases" element={<LeasesPage />} />
        </Routes>
      </main>
    </div>
  );
}
