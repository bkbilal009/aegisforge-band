# Run Instructions

## Build Docker Image
```bash
docker build -t exposure-stage-1 .
```

## Run Container
```bash
docker run -d -p 8080:8080 -e PORT=8080 --name exposure-1 exposure-stage-1
```

## Run Tests
```bash
pytest test_app.py
```
