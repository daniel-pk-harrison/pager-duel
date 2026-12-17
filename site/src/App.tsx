import { HashRouter, Link, Route, Routes } from "react-router-dom";
import { MatchList } from "./MatchList";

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
