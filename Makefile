.PHONY: test docker-build docker-test

test:
	python3 -m unittest discover -s tests -v

docker-build:
	docker build -t report-stats .

docker-test: docker-build
	docker run --rm --entrypoint python3 report-stats -m unittest discover -s tests -v
