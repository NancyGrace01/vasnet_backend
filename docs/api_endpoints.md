# Vasnet API Endpoints

This document lists all API endpoints for the **Vasnet Backend**, currently deployed at:

> **Base URL:** `https://vasnetapi.pythonanywhere.com/api/`

All endpoints are prefixed with `/api/`.


## Authentication

| Method | Endpoint | Description | Body Example |
|--------|-----------|--------------|---------------|
| **POST** | `/api/signup/` | Register a new user using username, email, and phone number. | ```json { "username": "Nancy", "email": "nancy@example.com", "phone": "08123456789" }``` |
| **POST** | `/api/login/` | Login using phone number (no password required). | ```json { "phone": "08123456789" }``` |


## Games

| Method | Endpoint | Description |
|--------|-----------|-------------|
| **GET** | `/api/games/` | Retrieve all available games. |
| **POST** | `/api/games/` | Create a new game record. |
| **GET** | `/api/games/{id}/` | Retrieve a specific game’s details. |
| **PATCH / PUT / DELETE** | `/api/games/{id}/` | Update or delete a game record. |


## Categories

| Method | Endpoint | Description |
|--------|-----------|-------------|
| **GET** | `/api/categories/` | Retrieve all categories. |
| **POST** | `/api/categories/` | Create a new category. |
| **GET** | `/api/categories/{id}/` | Retrieve a specific category. |


## Questions

| Method | Endpoint | Description |
|--------|-----------|-------------|
| **GET** | `/api/questions/` | Retrieve all questions. |
| **POST** | `/api/questions/` | Add a new question. |
| **GET** | `/api/questions/{id}/` | Retrieve a specific question. |
| **POST** | `/api/questions/{id}/answer/` | Submit an answer to a question. |


## Users

| Method | Endpoint | Description |
|--------|-----------|-------------|
| **GET** | `/api/users/` | List all users. |
| **POST** | `/api/users/` | Create a user (admin use). |
| **GET** | `/api/users/{id}/` | Retrieve user details. |
| **GET / PATCH** | `/api/users/{id}/wallet/` | View or update a user’s wallet. |


## Transactions

| Method | Endpoint | Description |
|--------|-----------|-------------|
| **GET** | `/api/transactions/` | List all transactions. |
| **POST** | `/api/transactions/` | Create a new transaction. |
| **GET** | `/api/transactions/{id}/` | Retrieve transaction details. |


## Leaderboard

| Method | Endpoint | Description |
|--------|-----------|-------------|
| **GET** | `/api/leaderboard/` | Retrieve current leaderboard standings. |


## Winners

| Method | Endpoint | Description |
|--------|-----------|-------------|
| **GET** | `/api/winners/` | Retrieve all winners. |
| **POST** | `/api/winners/` | Create a new winner entry. |
| **GET** | `/api/winners/{id}/` | Retrieve a specific winner. |
| **PATCH** | `/api/winners/{id}/mark_paid/` | Mark a winner as paid. |


## Notes

- All responses are in JSON format.
- Authentication is currently phone-based (no passwords required).
- Default user fields: `username`, `email`, `phone`, `wallet_points`, `total_points`, `is_admin`, etc.
- `ALLOWED_HOSTS` includes both local and Render domains.


## Example Usage (cURL)

```bash
# Signup
curl -X POST https://vasnetapi.pythonanywhere.com/api/signup/ \
-H "Content-Type: application/json" \
-d '{"username": "Nancy", "email": "nancy@example.com", "phone": "08123456789"}'

# Login
curl -X POST https://vasnetapi.pythonanywhere.com/api/login/ \
-H "Content-Type: application/json" \
-d '{"phone": "08123456789"}'
