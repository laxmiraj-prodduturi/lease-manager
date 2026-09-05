import PropertiesPage from "./pages/PropertiesPage";
import ChatWidget from "./components/ChatWidget";

export default function App() {
  return (
    <div className="app">
      <nav className="nav">
        <span className="brand">
          <span className="brand-mark">LM</span>
          Lease Manager
        </span>
      </nav>
      <main className="content">
        <PropertiesPage />
      </main>
      <ChatWidget />
    </div>
  );
}
