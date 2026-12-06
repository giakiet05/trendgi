import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { RouterProvider } from 'react-router';
import { AppProviders } from './app/context';
import { router } from './app/router';
import './styles/index.css';

const element=document.getElementById('root');
if(!element)throw new Error('Dashboard root element is missing');
createRoot(element).render(<StrictMode><AppProviders><RouterProvider router={router}/></AppProviders></StrictMode>);
