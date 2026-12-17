import { HashRouter, Link, Route, Routes } from "react-router-dom";

// Placeholder until task 4 adds the real MatchList page and data layer.
function MatchList() {
  return (
    <p className="empty">
      No matches exported yet — run <code>pager-duel site export</code>.
    </p>
  );
}

export default function App() {
  return (
    <HashRouter>
      <header className="topbar">
        <h1>pager-duel</h1>
        <nav>
          <Link to="/">Matches</Link>
          <Link to="/results">Results</Link>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<MatchList />} />
        </Routes>
      </main>
    </HashRouter>
  );
}
