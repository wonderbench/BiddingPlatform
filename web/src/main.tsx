import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { AppThemeRoot } from './theme/AppThemeRoot';
import App from './App';
import './styles/tokens.css';
import './index.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AppThemeRoot>
      <App />
    </AppThemeRoot>
  </StrictMode>,
);
